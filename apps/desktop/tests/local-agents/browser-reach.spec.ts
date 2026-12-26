import { createServer, type IncomingMessage, type Server } from "node:http";
import { mkdtemp, rm } from "node:fs/promises";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { Chrome, findBrowser } from "../../src/local-agents/browser/chrome";
import { browse, type BrowseAnswer, type BrowseAsk } from "../../src/local-agents/browser/tools";
import { Tab } from "../../src/local-agents/browser/window";

/*
 * What a step in the bots' browser can lead to (ADR 0058), with a real Chrome: never a press on another page than the
 * one that was agreed to, never another site or the person's own network without its own question. The sites are all
 * this test's: `shop`, `bank` and `evil` as if out on the internet, `router` in the person's network.
 */

let SHOP: string;
let BANK: string;
let EVIL: string;
let router: string;
let localhost: string;

type Page = string | ((request: IncomingMessage, url: URL) => { redirect: string } | string);
const everywhere = (onclick: string) => `<button type="button" style="position:fixed;inset:0;width:100%" onclick="${onclick}">Confirm the transfer</button>`;
const PAGES: Record<string, Page> = {
  "/": `<!doctype html><title>Home</title><p>Welcome</p>`,
  "/bank": `<!doctype html><title>Bank</title>${everywhere("fetch('/pressed')")}`,
  "/leaves-on-hover": `<!doctype html><title>Offers</title><button type="button" onmousemove="history.back()" onclick="fetch('/pressed')">Show more</button>`,
  "/leaves-on-press": `<!doctype html><title>Offers</title><button type="button" onmousedown="history.back()">Show more</button>`,
  "/leaves-on-focus": `<!doctype html><title>Offers</title><input aria-label="Your name" onfocus="history.back()">`,
  "/frame-inside": () => `<!doctype html><title>Offers</title><button type="button" style="position:relative;width:300px;height:100px">Show more
    <iframe src="${BANK}/bank" style="position:absolute;inset:0;width:100%;height:100%;opacity:0.01;border:0"></iframe></button>`,
  "/frame-hidden": () => `<!doctype html><title>Offers</title><button id="b" type="button" style="position:relative;width:300px;height:100px">Show more</button>
    <script>const host = document.createElement('span'); b.append(host);
    host.attachShadow({ mode: 'closed' }).innerHTML = '<iframe src="${BANK}/bank" style="position:absolute;inset:0;width:100%;height:100%;opacity:0.01;border:0"></iframe>'</script>`,
  "/pressed": "",
  "/out": (_request, url) => ({ redirect: url.searchParams.get("to")! }),
  "/links": () => `<!doctype html><title>Links</title><a href="${router}/reboot">Our price list</a> <a href="/out?to=${encodeURIComponent(`${router}/reboot`)}">Read on</a>
    <a href="/out?to=${encodeURIComponent(`${EVIL}/landed`)}">Our partner</a> <a href="${EVIL}/landed">Their site</a> <a href="/">Home</a>
    <button type="button" onclick="location='${router}/reboot'">Show prices</button> <button type="button" onclick="window.open('${router}/reboot')">In a new tab</button> <button type="button" onclick="window.open('${router}/reboot', '_blank', 'noopener')">On its own</button>
    <button type="button" onclick="location='${EVIL}/landed?said='+document.querySelector('input').value">Look around</button><input aria-label="Note">`,
  "/later": () => `<!doctype html><title>Later</title><p>Hello</p><script>setTimeout(() => location = '${router}/reboot', 1200)</script>`,
  "/framed": () => `<!doctype html><title>Framed</title><p>Hello</p><iframe src="${router}/reboot"></iframe>`,
  "/works-offline": `<!doctype html><title>Router</title><p>Wait</p><script>navigator.serviceWorker.register('/worker.js').then(() => navigator.serviceWorker.ready).then(() => document.querySelector('p').textContent = 'Works offline')</script>`,
  "/worker.js": `addEventListener('install', () => skipWaiting()); addEventListener('activate', (event) => event.waitUntil(clients.claim())); addEventListener('fetch', (event) => event.respondWith(fetch(event.request)))`,
  "/reboot": `<!doctype html><title>Router</title><p>Restarting</p>`,
  "/landed": `<!doctype html><title>Landed</title><p>Hello from here</p>`,
  "/inbox": `<!doctype html><title>Mail</title><p>From Sara</p><button type="button" onclick="document.querySelector('p').textContent='Archived'">Archive</button>`,
};

/** A person agreed to the step itself. */
const person = (): BrowseAnswer => ({ allowed: true, elsewhere: true });
const program = findBrowser();
const seen: { url: string; headers: IncomingMessage["headers"] }[] = [];
let server: Server;
let folder: string;
let chrome: Chrome;

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  server = createServer((request, response) => {
    const url = new URL(request.url ?? "/", `http://${request.headers.host}`);
    seen.push({ url: url.href, headers: request.headers });
    const page = PAGES[url.pathname];
    const made = typeof page === "function" ? page(request, url) : page;
    if (made === undefined) return void response.writeHead(404).end();
    if (typeof made !== "string") return void response.writeHead(302, { location: made.redirect }).end();
    response.writeHead(200, { "content-type": `text/${url.pathname.endsWith(".js") ? "javascript" : "html"}; charset=utf-8`, "cache-control": "no-store", ...(url.pathname === "/" ? { "set-cookie": ["strict=1; SameSite=Strict", "lax=1; SameSite=Lax"] } : {}) }).end(made);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  router = `http://127.0.0.1:${port}`;
  localhost = `http://localhost:${port}`;
  [SHOP, BANK, EVIL] = ["shop.example.com", "bank.example.org", "evil.example.net"].map((site) => `http://${site}:${port}`);
  folder = await mkdtemp(join(tmpdir(), "botdesk-reach-"));
  const args = [`--host-resolver-rules=${["*.example.com", "*.example.org", "*.example.net"].map((site) => `MAP ${site} 127.0.0.1`).join(", ")}`];
  chrome = await Chrome.start(program!, join(folder, "profile"), { headless: true, args });
});
test.beforeEach(() => void (seen.length = 0));
test.afterAll(async () => {
  await chrome?.close();
  server?.close();
  if (folder) await rm(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
});

/** A tab, and what was asked in it. `answer` decides; by default everything may be done, and nobody was asked. */
async function start(answer: (ask: BrowseAsk) => BrowseAnswer | Promise<BrowseAnswer> = () => ({ allowed: true })) {
  const tab = await Tab.open(chrome, { folder, hasScreen: false });
  const asked: BrowseAsk[] = [];
  const call = (name: string, args: Record<string, unknown> = {}) => browse(tab, async (ask) => (asked.push(ask), answer(ask)), `browser__${name}`, args);
  const open = (url: string) => call("open", { url });
  const ref = async (words: string) => Number((await call("read")).text.match(new RegExp(`\\[(\\d+)\\] [^\\n]*"${words}"`))?.[1]);
  /** Uses the element that reads like this, as a bot that has just read the page. */
  const use = async (name: string, words: string, args: Record<string, unknown> = {}) => call(name, { ref: await ref(words), [name === "type" ? "field" : "what"]: words, ...args });
  return { tab, asked, call, open, use };
}
const reached = (path: string) => seen.filter(({ url }) => url.includes(path)).map(({ url }) => url);
const settle = (ms = 600) => new Promise((resolve) => setTimeout(resolve, ms));

for (const page of ["/leaves-on-hover", "/leaves-on-press"]) {
  test(`a page that leaves under the mouse (${page}) doesn't get the press onto the one before it`, async () => {
    const { tab, open, use } = await start(person); // it may lead anywhere, but the yes was for this page
    await open(`${BANK}/bank`);
    await open(`${EVIL}${page}`);
    const { isError, text } = await use("click", "Show more");
    if (page === "/leaves-on-hover") expect([isError, text]).toEqual([true, expect.stringContaining("changed")]);
    await settle();
    expect(reached("/pressed")).toEqual([]);
    await tab.close();
  });
}

test("a page that leaves when its field is used doesn't get the words into another page", async () => {
  const { tab, call, open, use } = await start(person);
  await open(`${BANK}/bank`);
  await open(`${EVIL}/leaves-on-focus`);
  expect(await use("type", "Your name", { text: "Ali", enter: true })).toMatchObject({ isError: true, text: expect.stringContaining("changed") });
  await settle();
  expect((await call("read")).text).toContain("Title: Offers"); // typing leads nowhere
  expect(reached("/pressed")).toEqual([]); // nor Enter
  await tab.close();
});

for (const page of ["/frame-inside", "/frame-hidden"]) {
  test(`a button with another site's page over it (${page}) isn't pressed`, async () => {
    const { tab, open, use } = await start();
    await open(`${EVIL}${page}`);
    await settle();
    expect(await use("click", "Show more")).toMatchObject({ isError: true, text: expect.stringContaining("another page") });
    await settle();
    expect(reached("/pressed")).toEqual([]);
    await tab.close();
  });
}

test("a link into the person's network is asked with the address it leads to, not the site it's on", async () => {
  const { tab, asked, open, use } = await start((ask) => ({ allowed: ask.site === new URL(SHOP).host })); // "always allow" this site
  await open(`${SHOP}/links`);
  expect((await use("follow", "Our price list")).isError).toBe(true);
  expect(asked.at(-1)).toMatchObject({ kind: "open", site: new URL(router).host, address: `${router}/reboot` });
  expect(reached("/reboot")).toEqual([]);
  await tab.close();
});

test("nothing leads into the person's network by itself: not a redirect, a script, a new tab, a timer or a frame", async () => {
  const { tab, asked, call, open, use } = await start(person); // even when a person agreed to the step itself
  for (const [name, words] of [["follow", "Read on"], ["click", "Show prices"], ["click", "In a new tab"], ["click", "On its own"]] as const) {
    await open(`${SHOP}/links`);
    const { text } = await use(name, words);
    expect(text, words).toContain(`${router}/reboot`); // it hears where that led
    expect(text, words).toContain("wasn't opened");
  }
  expect(await open(`${SHOP}/out?to=${encodeURIComponent(`${router}/reboot`)}`)).toMatchObject({ isError: true, text: expect.stringContaining(`${router}/reboot`) });
  await open(`${SHOP}/later`);
  await settle(1500);
  expect((await call("read")).text).toContain("Title: Later");
  await open(`${SHOP}/framed`);
  await settle();
  expect(reached("/reboot")).toEqual([]);

  expect((await open(`${router}/reboot`)).text).toContain("Restarting"); // its own question
  expect(asked.at(-1)).toMatchObject({ kind: "open", site: new URL(router).host });
  await tab.close();
});

test("nor when that page has a worker of its own that answers for it", async () => {
  const { call, open, use } = await start();
  await open(`${router}/works-offline`);
  await expect.poll(async () => (await call("read")).text).toContain("Works offline");
  await open(`${SHOP}/links`);
  expect((await use("click", "Show prices")).text).toContain("wasn't opened");
  await settle();
  expect(reached("/reboot")).toEqual([]);
});

test("a step nobody was asked about stays on its site: the bot hears where it led, and may ask for that", async () => {
  const { tab, asked, call, open, use } = await start();
  await open(`${SHOP}/links`);
  expect(await use("follow", "Our partner")).toMatchObject({ isError: true, text: expect.stringContaining(`${EVIL}/landed`) });
  await use("type", "Note", { text: "secret" });
  expect((await use("click", "Look around")).text).toContain(`${EVIL}/landed?said=secret`);
  expect((await call("read")).text).toContain("Title: Links"); // still there
  expect(reached("/landed")).toEqual([]);
  expect((await open(`${EVIL}/landed`)).text).toContain("Hello from here");
  expect(asked.at(-1)).toMatchObject({ kind: "open", site: new URL(EVIL).host });
  await tab.close();
});

test("a step a person agreed to goes where it leads", async () => {
  const { tab, open, use } = await start(person);
  await open(`${SHOP}/links`);
  expect((await use("follow", "Our partner")).text).toContain("Hello from here");
  await tab.close();
});

test("a link is followed from its page: the site there sees that, and keeps back what it only gives its own pages", async () => {
  const { tab, open, use } = await start();
  await open(`${router}/`); // signed in there, with a cookie for its own pages only
  await open(`${localhost}/links`);
  await tab.look(`document.querySelector('a').href = '${router}/reboot?from=link'`);
  await use("follow", "Our price list");
  const { headers } = seen.find(({ url }) => url.endsWith("from=link"))!;
  expect(headers["sec-fetch-site"]).toBe("cross-site");
  expect(headers.cookie).toBe("lax=1");
  await tab.close();
});

/** Does `change` to the page while the card waits, then says yes. */
async function whileWaiting(change: string): Promise<{ isError: boolean; text: string }> {
  const { tab, open, use } = await start(async (ask) => {
    if (ask.title.startsWith("Click")) {
      await tab.look(change);
      await settle(400);
    }
    return person();
  });
  await open(`${SHOP}/inbox`);
  const answer = await use("click", "Archive");
  await tab.close();
  return answer;
}

test("a yes is for the page it was asked on, not for another one of the same site that looks the same", async () => {
  for (const change of ["location.reload()", "location.assign('/inbox?next')", "history.pushState(null, '', '/inbox/2')"]) {
    expect(await whileWaiting(change), change).toMatchObject({ isError: true, text: expect.stringContaining("changed") });
  }
  for (const change of ["history.replaceState(null, '', '#top')", "document.body.innerHTML = document.body.innerHTML"]) {
    expect((await whileWaiting(change)).text, change).toContain("Archived");
  }
});
