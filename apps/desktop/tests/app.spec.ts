import { _electron as electron, expect, test, type ElectronApplication } from "@playwright/test";
import electronPath from "electron";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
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

test.afterAll(() => new Promise<void>((resolve) => server.close(() => resolve())));

test.beforeEach(() => {
  userData = mkdtempSync(join(tmpdir(), "botdesk-desktop-test-"));
});

test.afterEach(async () => {
  await app?.close();
  app = null;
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
  expect(bridge).toEqual({ keys: ["isDesktop", "localAgents", "notify", "setWaitingCount", "version"], isDesktop: true, node: "undefined", process: "undefined" });

  // A message over the bridge reaches the main process.
  const count = electronApp.evaluate(({ ipcMain }) => new Promise((resolve) => ipcMain.once("botdesk:waiting-count", (_event, n) => resolve(n))));
  await page.evaluate(() => (window as unknown as { botdesk: { setWaitingCount(n: number): void } }).botdesk.setWaitingCount(3));
  expect(await count).toBe(3);

  // Pages can't open windows, and a link to a non-web scheme goes nowhere (web links would open in the normal browser).
  expect(await page.evaluate(() => window.open(location.href) === null)).toBe(true);
  await page.evaluate(() => {
    location.href = "file:///C:/";
  });
  await page.waitForTimeout(500);
  expect(new URL(page.url()).origin).toBe(serverUrl);
  expect(electronApp.windows()).toHaveLength(1);
});

/** The page's view of `window.botdesk.localAgents`. */
type Bridge = {
  botdesk: {
    localAgents: {
      getState(): Promise<Record<string, unknown>>;
      link(input: Record<string, unknown>): Promise<Record<string, unknown>>;
      unlink(): Promise<Record<string, unknown>>;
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

test("pages that aren't the server's can't use local agents", async () => {
  const electronApp = await launch({ BOTDESK_SERVER_URL: "http://127.0.0.1:9" }); // the offline page, a file
  const page = await electronApp.firstWindow();
  await expect(page.getByRole("heading", { name: "Can't reach BotDesk" })).toBeVisible();
  const answer = await page.evaluate(() =>
    (window as unknown as Bridge).botdesk.localAgents.getState().then(
      () => "answered",
      (error: Error) => error.message,
    ),
  );
  expect(answer).toBe("Only BotDesk's own pages can use this.");
});
