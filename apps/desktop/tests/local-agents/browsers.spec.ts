import { createServer, type Server } from "node:http";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { Browsers } from "../../src/local-agents/browser/browsers";
import { findBrowser } from "../../src/local-agents/browser/chrome";
import type { BrowseAsk } from "../../src/local-agents/browser/tools";

/* The bots' browsers together, with a real Chrome (ADR 0058): one for each bot, one tab for each chat. */

const program = findBrowser();
let server: Server;
let site: string;
let root: string;
let browsers: Browsers;

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  server = createServer((request, response) => {
    const type = { "content-type": "text/html; charset=utf-8" };
    if (request.url === "/report") return void response.writeHead(200, { "content-type": "application/octet-stream", "content-disposition": 'attachment; filename="march report.csv"' }).end("a,b\n1,2\n");
    if (request.url === "/sign-in") return void response.writeHead(200, { ...type, "set-cookie": "who=ali; Max-Age=3600" }).end("<title>Signed in</title><p>Welcome</p>");
    response.writeHead(200, type).end(`<title>Shop</title><p>Hello ${request.headers.cookie ?? "stranger"}</p><p>${request.url}</p><a href="/report">Download the report</a>`);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  site = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
test.beforeEach(async () => {
  root = await mkdtemp(join(tmpdir(), "botdesk-browsers-"));
  browsers = new Browsers({ folder: join(root, "profiles"), headless: true, hasScreen: false });
});
test.afterEach(async () => {
  await browsers.closeAll();
  await rm(root, { recursive: true, force: true, maxRetries: 20, retryDelay: 200 });
});
test.afterAll(() => server?.close());

const asked: BrowseAsk[] = [];
const yes = async (ask: BrowseAsk) => {
  asked.push(ask);
  return { allowed: true };
};
const call = (bot: string, chat: string, name: string, args: Record<string, unknown> = {}) => browsers.call({ botId: bot, threadId: chat, folder: root }, yes, `browser__${name}`, args);

test("each chat has its own tab, each bot its own sign-ins, and those are still there the next day", async () => {
  await call("nova", "one", "open", { url: `${site}/sign-in` });
  await call("nova", "two", "open", { url: `${site}/two` });
  const [first, second, other] = await Promise.all([call("nova", "one", "read"), call("nova", "two", "read"), call("ziggy", "one", "open", { url: `${site}/` })]);
  expect(first.text).toContain("Welcome");
  expect(second.text).toMatch(/Hello who=ali[\s\S]*\/two/);
  expect(other.text).toContain("Hello stranger");

  await browsers.closeAll();
  expect((await call("nova", "one", "read")).text).toContain("No page is open");
  expect((await call("nova", "one", "open", { url: `${site}/` })).text).toContain("Hello who=ali");
});

test("the sign-ins are gone when the person forgets them, also while a page is open", async () => {
  expect(browsers.kept()).toBe(false);
  await call("nova", "one", "open", { url: `${site}/sign-in` });
  expect(browsers.kept()).toBe(true);
  await browsers.forget();
  expect(browsers.kept()).toBe(false);
  expect((await call("nova", "one", "open", { url: `${site}/` })).text).toContain("Hello stranger");
});

test("a file a page gives lands in the working folder, and the bot hears where", async () => {
  await call("nova", "one", "open", { url: `${site}/` });
  const page = await call("nova", "one", "read");
  let said = (await call("nova", "one", "follow", { ref: Number(page.text.match(/\[(\d+)\] link "Download the report"/)?.[1]) })).text;
  await expect.poll(async () => (said += (await call("nova", "one", "read")).text)).toContain("from-the-web/march report.csv"); // said once
  expect(await readFile(join(root, "from-the-web", "march report.csv"), "utf8")).toBe("a,b\n1,2\n");
});

test("it closes some time after the last use, and not while it's used", async () => {
  await browsers.closeAll();
  browsers = new Browsers({ folder: join(root, "profiles"), headless: true, hasScreen: false, idleMs: 700 });
  await call("nova", "one", "open", { url: `${site}/` });
  for (let i = 0; i < 4; i++) {
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect((await call("nova", "one", "read")).isError).toBe(false);
  }
  // A turn that was put aside until a person answers finds the page as it was.
  await browsers.call({ botId: "nova", threadId: "one", folder: root }, async () => ({ allowed: false, later: true }), "browser__read", {});
  await new Promise((resolve) => setTimeout(resolve, 1500));
  expect((await call("nova", "one", "read")).isError).toBe(false);
  await new Promise((resolve) => setTimeout(resolve, 1500));
  expect(await call("nova", "one", "read")).toMatchObject({ isError: true, text: expect.stringContaining("Open") });
});

test("without a browser on the computer nothing is offered, and a call says why", async () => {
  const none = new Browsers({ folder: root, program: () => null });
  expect(none.available()).toBe(false);
  expect(await none.call({ botId: "nova", threadId: "one", folder: root }, yes, "browser__open", { url: site })).toMatchObject({ isError: true, text: expect.stringContaining("no Chrome") });
});
