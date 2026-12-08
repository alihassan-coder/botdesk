import { _electron as electron, expect, test, type ElectronApplication } from "@playwright/test";
import electronPath from "electron";
import { mkdtempSync, rmSync } from "node:fs";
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
