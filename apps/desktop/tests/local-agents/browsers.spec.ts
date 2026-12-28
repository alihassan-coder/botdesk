import { createServer, type Server } from "node:http";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { Browsers } from "../../src/local-agents/browser/browsers";
import { findBrowser } from "../../src/local-agents/browser/chrome";
import type { BrowseAsk } from "../../src/local-agents/browser/tools";

/* The bots' browsers together, with a real Chrome (ADR 0058, 0064): one for each bot, one tab for each chat. */

const program = findBrowser();
let server: Server;
let site: string;
let root: string;
let browsers: Browsers;
/** Of the file without an end. */
let sent = 0;
let cutOff = false;

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  server = createServer((request, response) => {
    const type = { "content-type": "text/html; charset=utf-8" };
    if (request.url === "/report") return void response.writeHead(200, { "content-type": "application/octet-stream", "content-disposition": 'attachment; filename="march report.csv"' }).end("a,b\n1,2\n");
    if (request.url === "/drops") return void response.writeHead(200, type).end(`<title>Blog</title><p>Read this</p><script>setTimeout(() => location = '/report', 300)</script>`);
    if (request.url === "/buttons") return void response.writeHead(200, type).end(`<title>Files</title><button type="button" onclick="location='/report'">Get the report</button>
      <button type="button" onclick="const f=document.createElement('iframe'); f.src='/report'; document.body.append(f)">Get it quietly</button> <button type="button" onclick="window.open('/report')">Get it in a tab</button><button type="button" onclick="location='/huge'">Get everything</button>`);
    if (request.url === "/huge") {
      // Nobody is told how big it is, and it never ends by itself.
      response.writeHead(200, { "content-type": "application/octet-stream", "content-disposition": 'attachment; filename="huge.bin"' });
      const more = setInterval(() => (response.write(Buffer.alloc(64 * 1024)), (sent += 64 * 1024)), 10);
      return void response.on("close", () => (clearInterval(more), (cutOff = true)));
    }
    if (request.url === "/trash") return void response.writeHead(200, type).end(`<title>Trash</title><button type="button" onclick="fetch('/remove',{method:'POST',body:'{&quot;what&quot;:7}'}).catch(()=>0)">Remove</button>`);
    if (request.url === "/sign-in") return void response.writeHead(200, { ...type, "set-cookie": "who=ali; Max-Age=3600" }).end("<title>Signed in</title><p>Welcome</p>");
    response.writeHead(200, type).end(`<title>Shop</title><p>Hello ${request.headers.cookie ?? "stranger"}</p><p>${request.url}</p><a href="/report">Download the report</a>`);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  site = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
test.beforeEach(async () => {
  asked.length = 0;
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

test("a site where something was refused is named until the person stops that, for a browser that runs and for one that's closed", async () => {
  const no = async (ask: BrowseAsk) => ({ allowed: ask.kind !== "send" });
  for (const bot of ["nova", "ziggy"]) {
    await call(bot, "one", "open", { url: `${site}/trash` });
    const ref = Number((await call(bot, "one", "read")).text.match(/\[(\d+)\] button "Remove"/)?.[1]);
    expect((await browsers.call({ botId: bot, threadId: "one", folder: root }, no, "browser__click", { ref, what: "Remove" })).text).toContain("wasn't sent");
    if (bot === "nova") await browsers.closeAll();
  }
  expect(browsers.asksOn()).toEqual(["127.0.0.1"]);
  browsers.stopsAsking("example.com");
  expect(browsers.asksOn()).toEqual(["127.0.0.1"]);
  browsers.stopsAsking("127.0.0.1");
  expect(browsers.asksOn()).toEqual([]);
  await browsers.closeAll();
  expect(browsers.asksOn()).toEqual([]); // nor is it written down
});

test("a file a page gives lands in the working folder, and the bot hears where", async () => {
  await call("nova", "one", "open", { url: `${site}/` });
  const page = await call("nova", "one", "read");
  let said = (await call("nova", "one", "follow", { ref: Number(page.text.match(/\[(\d+)\] link "Download the report"/)?.[1]) })).text;
  await expect.poll(async () => (said += (await call("nova", "one", "read")).text)).toContain("from-the-web/march report.csv"); // said once
  expect(await readFile(join(root, "from-the-web", "march report.csv"), "utf8")).toBe("a,b\n1,2\n");
  expect(asked.filter(({ kind }) => kind === "save")).toMatchObject([{ title: `Save a file from ${new URL(site).host}`, filled: [{ label: "File", value: "march report.csv, 8 bytes" }] }]);
});

/** Everything the bot hears until it's about this. */
async function hears(bot: string, about: string, said = ""): Promise<string> {
  await expect.poll(async () => (said += (await call(bot, "one", "read")).text), { timeout: 15_000 }).toContain(about);
  return said;
}
const use = async (bot: string, words: string) => {
  const page = await call(bot, "one", "read");
  return call(bot, "one", "click", { ref: Number(page.text.match(new RegExp(`\\[(\\d+)\\] button "${words}"`))?.[1]), what: words });
};

test("a file is only taken when the bot did something for it, whichever way the page gives it", async () => {
  const opened = await call("nova", "one", "open", { url: `${site}/drops` });
  expect(await hears("nova", '"march report.csv"', opened.text)).toContain("by itself, so it wasn't downloaded");
  await expect(readFile(join(root, "from-the-web", "march report.csv"))).rejects.toThrow();

  for (const words of ["Get the report", "Get it quietly", "Get it in a tab"]) {
    await call("nova", "one", "open", { url: `${site}/buttons` });
    await hears("nova", "from-the-web/march report.csv", (await use("nova", words)).text);
    await rm(join(root, "from-the-web"), { recursive: true });
  }
  expect((await call("nova", "one", "open", { url: `${site}/report` })).isError).toBe(false); // the address of the file itself
  await expect.poll(async () => readFile(join(root, "from-the-web", "march report.csv"), "utf8").catch(() => "")).toBe("a,b\n1,2\n");
});

test("a downloaded file has Windows' mark of the web, so that Windows warns before it's opened", async () => {
  test.skip(process.platform !== "win32", "Only Windows has it");
  await call("nova", "one", "open", { url: `${site}/report` });
  await expect.poll(async () => readFile(join(root, "from-the-web", "march report.csv:Zone.Identifier"), "utf8").catch(() => "")).toContain("ZoneId=3");
});

test("a file that's too big is stopped while it downloads", async () => {
  browsers = new Browsers({ folder: join(root, "profiles"), headless: true, hasScreen: false, maxDownload: 1024 * 1024 });
  await call("nova", "one", "open", { url: `${site}/buttons` });
  await hears("nova", "huge.bin", (await use("nova", "Get everything")).text);
  await expect.poll(() => cutOff, { timeout: 10_000 }).toBe(true);
  expect(sent).toBeLessThan(40 * 1024 * 1024);
});

test("whoever links the computer next doesn't find the sign-ins of the one before, also when they couldn't be cleared at first", async () => {
  const folder = join(root, "profiles");
  let stuck = false;
  const again = (desktopId: string | null) => {
    browsers = new Browsers({
      folder,
      headless: true,
      hasScreen: false,
      remove: async (path) => {
        if (stuck) throw new Error("EBUSY");
        await rm(path, { recursive: true, force: true, maxRetries: 20, retryDelay: 150 });
      },
    });
    return browsers.belongTo(desktopId);
  };
  const who = async () => (await call("nova", "one", "open", { url: `${site}/` })).text;

  await again("desk-1");
  await call("nova", "one", "open", { url: `${site}/sign-in` });
  await browsers.closeAll();
  await again("desk-1"); // the app was started again
  expect(await who()).toContain("Hello who=ali");
  await browsers.closeAll();

  stuck = true; // something still uses the files
  await browsers.forget().catch(() => undefined);
  await again("desk-1");
  expect(await who()).toContain("couldn't be cleared"); // they were to be forgotten, whoever it is now
  await again("desk-2");
  expect(await who()).toContain("couldn't be cleared");
  stuck = false;
  expect(await who()).toContain("Hello stranger"); // tried again before the browser opens
  await browsers.closeAll();

  await call("nova", "one", "open", { url: `${site}/sign-in` });
  await browsers.closeAll();
  await again("desk-3"); // linked while the app wasn't there to forget
  expect(browsers.kept()).toBe(false);
  await call("nova", "one", "open", { url: `${site}/sign-in` });
  await browsers.closeAll();
  await again(null); // not linked any more
  expect(browsers.kept()).toBe(false);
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
