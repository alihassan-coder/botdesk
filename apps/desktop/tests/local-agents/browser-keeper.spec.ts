import { expect, test } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { createServer, type Server } from "node:http";
import { mkdtemp, rm } from "node:fs/promises";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { findBrowser } from "../../src/local-agents/browser/chrome";

/*
 * The app ends while something a page wants to send is held (ADR 0064), with a real Chrome. Chrome lets everything go
 * once nobody holds it any more, so it has to be gone first.
 */

const program = findBrowser();
const sent: string[] = [];
let server: Server;
let folder: string;
let address: string;

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  server = createServer((request, response) => {
    if (request.method !== "GET") sent.push(`${request.method} ${request.url}`);
    response.writeHead(200, { "content-type": "text/html" }).end("<!doctype html><script>if (location.pathname === '/') for (const keepalive of [false, true]) fetch('/order', { method: 'POST', keepalive, body: 'total=51' }).catch(() => {})</script>");
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  address = `http://127.0.0.1:${(server.address() as AddressInfo).port}/`;
  folder = await mkdtemp(join(tmpdir(), "botdesk-keeper-"));
});
test.afterAll(async () => {
  server?.close();
  if (folder) await rm(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
});

/** The app with a page whose two requests it holds; `browser` is Chrome's process. */
async function holding(profile: string): Promise<{ app: ChildProcess; browser: number }> {
  const app = spawn(process.execPath, [join(__dirname, "fixtures", "app-that-holds.cjs"), program!, join(folder, profile), address], { stdio: ["pipe", "pipe", "inherit"] });
  let said = "";
  await new Promise<void>((resolve, reject) => {
    app.once("exit", () => reject(new Error("The app ended by itself.")));
    app.stdout!.on("data", (chunk: Buffer) => (said += chunk).split("held").length > 2 && resolve());
  });
  return { app, browser: Number(/browser (\d+)/.exec(said)![1]) };
}

const isThere = (pid: number): boolean => {
  try {
    return process.kill(pid, 0);
  } catch {
    return false;
  }
};

for (const [how, end] of Object.entries<(app: ChildProcess) => unknown>({
  "is killed": (app) => app.kill("SIGKILL"),
  crashes: (app) => app.stdin!.write("crash\n"),
  "is closed": (app) => app.stdin!.write("close\n"),
}))
  test(`when the app ${how}, what it held is never sent, and its browser is gone`, async () => {
    for (let time = 1; time <= 3; time++) {
      const { app, browser } = await holding(`${how}-${time}`.replace(/ /g, "-"));
      const gone = new Promise((resolve) => app.once("exit", resolve));
      end(app);
      await gone;
      await expect.poll(() => isThere(browser), { timeout: 10_000 }).toBe(false);
      await new Promise((resolve) => setTimeout(resolve, 300));
      expect(sent).toEqual([]);
    }
  });
