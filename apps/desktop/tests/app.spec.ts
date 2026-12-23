import { _electron as electron, expect, test, type ElectronApplication } from "@playwright/test";
import electronPath from "electron";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";

/*
 * Opens the built app (`pnpm build` first; `pnpm test` does it) with its own empty data folder, so
 * a BotDesk you use every day is never touched. The "server" is a tiny local one started here, with
 * the desktop routes local agents use. The app looks for AI tools only in an empty folder
 * (BOTDESK_AGENTS_PATH), so the tests never start the ones installed on this computer.
 */

const desktop = join(__dirname, "..");
const { version } = JSON.parse(readFileSync(join(desktop, "package.json"), "utf8")) as { version: string };
/** The version the pretend update offers. */
const next = version.replace(/\d+$/, (patch) => String(Number(patch) + 1));
let userData: string;
let server: Server;
let serverUrl: string;
let app: ElectronApplication | null = null;

const FAKE_BOTDESK = `<!doctype html><html><head><meta name="application-name" content="botdesk"><title>Home · botdesk</title></head>
<body><h1>A BotDesk server</h1></body></html>`;
/** The desktop token the fake server accepts. */
const TOKEN = "bdd_" + "a".repeat(43);
/** What the app reported to PUT /desktop/agents. */
const reports: { appVersion: string; agents: { id: string; status: string }[] }[] = [];

test.beforeAll(async () => {
  server = createServer((req, res) => {
    const json = (status: number, body?: unknown) => res.writeHead(status, { "content-type": "application/json" }).end(body === undefined ? undefined : JSON.stringify(body));
    if (req.url === "/api/v1/health") return json(200, { status: "ok" });
    if (req.url?.startsWith("/api/v1/desktop")) {
      if (req.headers.authorization !== `Bearer ${TOKEN}`) return json(401, { detail: "This desktop isn't linked." });
      if (req.method === "GET" && req.url === "/api/v1/desktop") return json(200, { id: "desk-1", name: "Test PC" });
      if (req.method === "PUT" && req.url === "/api/v1/desktop/agents") {
        let body = "";
        req.on("data", (chunk) => (body += chunk)).on("end", () => {
          reports.push(JSON.parse(body));
          json(200, { id: "desk-1", name: "Test PC" });
        });
        return;
      }
      if (req.url.startsWith("/api/v1/desktop/turns/next")) return void setTimeout(() => json(204), 300); // nothing queued
      return json(404, { detail: "Not found" });
    }
    res.writeHead(200, { "content-type": "text/html" }).end(FAKE_BOTDESK);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("The test server has no port");
  serverUrl = `http://127.0.0.1:${address.port}`;
});

// A window just shut can leave a keep-alive connection open, which close() would wait on for ever.
test.afterAll(() => new Promise<void>((resolve) => {
  server.close(() => resolve());
  server.closeAllConnections();
}));

test.beforeEach(() => {
  userData = mkdtempSync(join(tmpdir(), "botdesk-desktop-test-"));
});

test.afterEach(async () => {
  // An app that doesn't quit within 10 seconds is killed, so one stuck close can't fail the test.
  const closing = app;
  app = null;
  if (closing) {
    const closed = await Promise.race([closing.close().then(() => true), new Promise<boolean>((resolve) => setTimeout(() => resolve(false), 10_000))]);
    if (!closed) closing.process().kill("SIGKILL");
  }
  rmSync(userData, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
});

async function launch(env: Record<string, string>) {
  const clean = Object.fromEntries(Object.entries(process.env).filter(([key, value]) => value !== undefined && !key.startsWith("BOTDESK_"))) as Record<string, string>;
  const noTools = join(userData, "no-tools");
  mkdirSync(noTools, { recursive: true });
  app = await electron.launch({
    executablePath: electronPath as unknown as string,
    args: [desktop],
    env: { ...clean, BOTDESK_USER_DATA: userData, BOTDESK_AGENTS_PATH: noTools, ...env },
  });
  return app;
}

test("opens the server's app home straight away: there's no address to type", async () => {
  const electronApp = await launch({ BOTDESK_SERVER_URL: serverUrl });
  const page = await electronApp.firstWindow();

  await expect(page.getByRole("heading", { name: "A BotDesk server" })).toBeVisible();
  expect(page.url()).toBe(`${serverUrl}/home`);
  expect(electronApp.windows()).toHaveLength(1);
});

test("a server it can't reach gets a page that says so", async () => {
  const electronApp = await launch({ BOTDESK_SERVER_URL: "http://127.0.0.1:9" }); // nothing listens there
  const page = await electronApp.firstWindow();

  await expect(page.getByRole("heading", { name: "Can't reach BotDesk" })).toBeVisible();
  await expect(page.locator("#server")).toHaveText("http://127.0.0.1:9");
});

test("the server's page gets the bridge and nothing else, and can't leave the server", async () => {
  const electronApp = await launch({ BOTDESK_SERVER_URL: serverUrl });
  const page = await electronApp.firstWindow();
  await expect(page.getByRole("heading", { name: "A BotDesk server" })).toBeVisible();

  const bridge = await page.evaluate(() => {
    const b = (window as unknown as { botdesk: Record<string, unknown> }).botdesk;
    return { keys: Object.keys(b).sort(), isDesktop: b.isDesktop, node: typeof (window as { require?: unknown }).require, process: typeof (window as { process?: unknown }).process };
  });
  expect(bridge).toEqual({ keys: ["isDesktop", "localAgents", "notify", "setWaitingCount", "updates", "version"], isDesktop: true, node: "undefined", process: "undefined" });

  // A message over the bridge reaches the main process. The listener is in place before the page
  // sends (a slower machine could otherwise send first, and the test would wait for ever).
  await electronApp.evaluate(({ ipcMain }) => {
    (globalThis as { waitingCount?: Promise<unknown> }).waitingCount = new Promise((resolve) => ipcMain.once("botdesk:waiting-count", (_event, n) => resolve(n)));
  });
  await page.evaluate(() => (window as unknown as { botdesk: { setWaitingCount(n: number): void } }).botdesk.setWaitingCount(3));
  expect(await electronApp.evaluate(() => (globalThis as { waitingCount?: Promise<unknown> }).waitingCount)).toBe(3);

  // Pages can't open windows: a web link goes to the normal browser instead, and a link to a non-web
  // scheme goes nowhere. The normal browser is recorded, not opened (with no desktop, as in CI, opening
  // one never ends and the app can't quit).
  await electronApp.evaluate(({ shell }) => {
    const opened: string[] = [];
    (globalThis as { opened?: string[] }).opened = opened;
    shell.openExternal = async (url: string) => void opened.push(url);
  });
  expect(await page.evaluate(() => window.open(location.href) === null)).toBe(true);
  await page.evaluate(() => {
    location.href = "file:///C:/";
  });
  await page.waitForTimeout(500);
  expect(new URL(page.url()).origin).toBe(serverUrl);
  expect(electronApp.windows()).toHaveLength(1);
  // Only the web link went to the normal browser; the file: one went nowhere.
  expect(await electronApp.evaluate(() => (globalThis as { opened?: string[] }).opened)).toEqual([page.url()]);
});

/** The page's view of `window.botdesk.localAgents`. */
type Bridge = {
  botdesk: {
    localAgents: {
      getState(): Promise<Record<string, unknown>>;
      detect(): Promise<Record<string, unknown>>;
      link(input: Record<string, unknown>): Promise<Record<string, unknown>>;
      unlink(): Promise<Record<string, unknown>>;
      onChange(listener: (state: Record<string, unknown>) => void): () => void;
    };
    updates: {
      getState(): Promise<Record<string, unknown>>;
      check(): Promise<Record<string, unknown>>;
      install(): Promise<void>;
      onChange(listener: (state: Record<string, unknown>) => void): () => void;
    };
  };
};

test("local agents: the page checks the tools, links this computer without ever getting the token back, and unlinks", async () => {
  const electronApp = await launch({ BOTDESK_SERVER_URL: serverUrl });
  const page = await electronApp.firstWindow();
  await expect(page.getByRole("heading", { name: "A BotDesk server" })).toBeVisible();
  const getState = () => page.evaluate(() => (window as unknown as Bridge).botdesk.localAgents.getState());
  const link = (input: Record<string, unknown>) =>
    page.evaluate((value) => (window as unknown as Bridge).botdesk.localAgents.link(value).then((state) => state, (error: Error) => error.message), input);

  const first = await getState();
  expect(first).toMatchObject({ linked: false, desktopId: null, connection: "off", folder: join(homedir(), "BotDesk"), activeTurns: [], appVersion: expect.any(String), computerName: expect.any(String) });
  expect(typeof first.secureStorage).toBe("boolean");
  // The first look starts a check of the tools; none is installed where this app looks.
  await expect.poll(async () => (await getState()).detecting).toBe(false);
  expect(((await getState()).agents as { id: string; status: string }[]).map((a) => [a.id, a.status])).toEqual([
    ["claude-code", "not_installed"],
    ["codex", "not_installed"],
    ["opencode", "not_installed"],
    ["antigravity", "not_installed"],
    ["copilot", "not_installed"],
  ]);

  expect(await link({ desktopId: "desk-1", token: TOKEN, apiOrigin: "https://evil.example.com" })).toBe("Desktops link only to the server this window shows.");
  expect(await link({ desktopId: "desk-1", token: "bdd_" + "b".repeat(43), apiOrigin: serverUrl })).toBe("The server didn't accept this link. Try linking again.");

  const online = page.evaluate(
    () =>
      new Promise<Record<string, unknown>>((resolve) => {
        const off = (window as unknown as Bridge).botdesk.localAgents.onChange((state) => {
          if (state.connection === "online") {
            off();
            resolve(state);
          }
        });
      }),
  );
  const linked = await link({ desktopId: "desk-1", token: TOKEN, apiOrigin: serverUrl });
  expect(linked).toMatchObject({ linked: true, desktopId: "desk-1" });
  expect(JSON.stringify(linked)).not.toContain(TOKEN);
  expect(JSON.stringify(await online)).not.toContain(TOKEN);
  await expect.poll(() => reports.length).toBeGreaterThan(0);
  expect(reports.at(-1)?.agents.map((a) => a.status)).toEqual(["not_installed", "not_installed", "not_installed", "not_installed", "not_installed"]);

  expect(await page.evaluate(() => (window as unknown as Bridge).botdesk.localAgents.unlink())).toMatchObject({ linked: false, desktopId: null, connection: "off" });
});

test("pages that aren't the server's can't use local agents or updates", async () => {
  const electronApp = await launch({ BOTDESK_SERVER_URL: "http://127.0.0.1:9" }); // the offline page, a file
  const page = await electronApp.firstWindow();
  await expect(page.getByRole("heading", { name: "Can't reach BotDesk" })).toBeVisible();
  const answers = await page.evaluate(() => {
    const { localAgents, updates } = (window as unknown as Bridge).botdesk;
    const refused = (call: Promise<unknown>) => call.then(() => "answered", (error: Error) => error.message);
    return Promise.all([refused(localAgents.getState()), refused(localAgents.detect()), refused(updates.getState()), refused(updates.check()), refused(updates.install())]);
  });
  expect(answers).toEqual(Array(5).fill("Only BotDesk's own pages can use this."));
});

test("updates: while developing the app says it can't update itself", async () => {
  const electronApp = await launch({ BOTDESK_SERVER_URL: serverUrl });
  const page = await electronApp.firstWindow();
  await expect(page.getByRole("heading", { name: "A BotDesk server" })).toBeVisible();
  const state = await page.evaluate(() => (window as unknown as Bridge).botdesk.updates.check());
  expect(state).toEqual({ currentVersion: version, status: "unsupported", version: null, releaseNotes: null, releaseUrl: null, percent: null, checkedAt: null, error: null });
});

test("updates: BOTDESK_FAKE_UPDATE=1 plays a new version that downloads and is then ready", async () => {
  const electronApp = await launch({ BOTDESK_SERVER_URL: serverUrl, BOTDESK_FAKE_UPDATE: "1" });
  const page = await electronApp.firstWindow();
  await expect(page.getByRole("heading", { name: "A BotDesk server" })).toBeVisible();
  // The pretend update starts with the app and takes about 6 seconds: start from where it is now,
  // then follow it, so a slow machine that opens the page late still sees it through to "ready".
  const seen = await page.evaluate(
    () =>
      new Promise<string[]>((resolve) => {
        const seen: string[] = [];
        const updates = (window as unknown as Bridge).botdesk.updates;
        const note = (state: Record<string, unknown>) => {
          seen.push(`${state.status}${state.percent === null ? "" : ` ${state.percent}`}`);
          if (state.status === "ready") {
            off();
            resolve(seen);
          }
        };
        const off = updates.onChange(note);
        void updates.getState().then(note);
      }),
  );
  expect(seen.at(-1)).toBe("ready");
  // It downloaded on the way, unless the page only opened once it was done.
  if (seen[0] !== "ready") expect(seen.some((status) => status.startsWith("downloading"))).toBe(true);
  const ready = await page.evaluate(() => (window as unknown as Bridge).botdesk.updates.getState());
  expect(ready).toMatchObject({ currentVersion: version, status: "ready", version: next, releaseUrl: `https://github.com/alihassan-coder/botdesk/releases/tag/desktop-v${next}`, percent: null });
  expect(ready.releaseNotes).toContain("This is a pretend update");
  // Installing in fake mode only logs: the app keeps running.
  await page.evaluate(() => (window as unknown as Bridge).botdesk.updates.install());
  expect(await page.evaluate(() => document.title)).toContain("botdesk");
});
