import { _electron as electron, expect, test, type ElectronApplication } from "@playwright/test";
import electronPath from "electron";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";

/*
 * Opens the built app (`pnpm build` first; `pnpm test` does it) with its own empty data folder, so
 * a BotDesk you use every day is never touched. The "server" is a tiny local one started here.
 */

const desktop = join(__dirname, "..");
let userData: string;
let server: Server;
let serverUrl: string;
let app: ElectronApplication | null = null;

const FAKE_BOTDESK = `<!doctype html><html><head><meta name="application-name" content="botdesk"><title>Home · botdesk</title></head>
<body><h1>A BotDesk server</h1></body></html>`;

test.beforeAll(async () => {
  server = createServer((req, res) => {
    if (req.url === "/api/v1/health") return res.writeHead(200, { "content-type": "application/json" }).end('{"status":"ok"}');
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
  app = await electron.launch({
    executablePath: electronPath as unknown as string,
    args: [desktop],
    env: { ...clean, BOTDESK_USER_DATA: userData, ...env },
  });
  return app;
}

test("first launch of an installed app: the connect screen, prefilled with the live server", async () => {
  const electronApp = await launch({ BOTDESK_FORCE_CONNECT: "1" });
  const page = await electronApp.firstWindow();

  await expect(page.getByRole("heading", { name: "Connect to your BotDesk" })).toBeVisible();
  await expect(page.getByLabel("Server address")).toHaveValue("https://botdesk-app.vercel.app");
  // No "Cancel" on first launch: there's no server to go back to.
  await expect(page.getByRole("button", { name: "Cancel" })).toBeHidden();

  // Plain http to another computer is refused before anything is fetched.
  await page.getByLabel("Server address").fill("http://botdesk.example.com");
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByRole("status")).toHaveText(/Use an https:\/\/ address/);
});

test("connecting checks the server, then opens it in the main window and remembers it", async () => {
  const electronApp = await launch({ BOTDESK_FORCE_CONNECT: "1" });
  const connect = await electronApp.firstWindow();
  await connect.getByLabel("Server address").fill(serverUrl);
  const opened = electronApp.waitForEvent("window");
  await connect.getByRole("button", { name: "Connect" }).click();

  const main = await opened;
  await expect(main.getByRole("heading", { name: "A BotDesk server" })).toBeVisible();
  expect(new URL(main.url()).origin).toBe(serverUrl);
  const saved = JSON.parse(readFileSync(join(userData, "settings.json"), "utf8")) as { serverUrl?: string };
  expect(saved.serverUrl).toBe(serverUrl);
});

test("the server's page gets the bridge and nothing else, and can't leave the server", async () => {
  const electronApp = await launch({ BOTDESK_SERVER_URL: serverUrl });
  const page = await electronApp.firstWindow();
  await expect(page.getByRole("heading", { name: "A BotDesk server" })).toBeVisible();

  const bridge = await page.evaluate(() => {
    const b = (window as unknown as { botdesk: Record<string, unknown> }).botdesk;
    return { keys: Object.keys(b).sort(), isDesktop: b.isDesktop, node: typeof (window as { require?: unknown }).require, process: typeof (window as { process?: unknown }).process };
  });
  expect(bridge).toEqual({ keys: ["isDesktop", "notify", "setWaitingCount", "version"], isDesktop: true, node: "undefined", process: "undefined" });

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
