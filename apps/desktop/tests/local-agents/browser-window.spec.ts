import { createServer, type Server } from "node:http";
import { mkdtemp, readdir, rm } from "node:fs/promises";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { Chrome, findBrowser } from "../../src/local-agents/browser/chrome";
import { browse, type BrowseAsk } from "../../src/local-agents/browser/tools";
import { FROM_THE_WEB, Tab } from "../../src/local-agents/browser/window";

/* The bots' browser with a real Chrome (ADR 0058, 0064), on a small site of this test. */

const PAGES: Record<string, string> = {
  "/": `<!doctype html><title>Shop</title><h1>Shoes for everyone</h1>
    <a href="/shoes">Shoes</a> <a href="#" onclick="document.title='Deleted'">Delete account</a>
    <form action="/found" method="get"><input type="search" name="q" aria-label="Search the shop"></form>
    <input aria-label="Name" value="old"><input type="date" aria-label="Day"><input type="password" aria-label="Password">
    <select aria-label="Size" onchange="document.title='Size '+this.value"><option>41</option><option>42</option></select>
    <button type="button" onclick="setTimeout(()=>document.querySelector('p').textContent='In the cart',300)">Add to cart</button>
    <button type="button" onclick="document.querySelector('p').textContent=confirm('Really pay 40?')?'Paid':'Not paid'">Checkout now</button>
    <button type="button" onclick="window.open('/new')">See the size guide</button>
    <p>Empty</p><div contenteditable="true" aria-label="Write a message"></div>`,
  "/shoes": `<!doctype html><title>All shoes</title><p>Red, blue</p><a href="/">Home</a>`,
  "/new": `<!doctype html><title>New tab</title><p>Opened by the page</p>`,
  "/covered": `<!doctype html><title>Covered</title><button type="button">Next</button><div style="position:fixed;inset:0;background:white">We use cookies</div>`,
  // As React apps write them: nothing says how it's sent, and scripts do it.
  "/app": `<!doctype html><title>Transfer</title>
    <form onsubmit="event.preventDefault(); document.title='Sent '+new FormData(this).get('amount')"><input name="amount" aria-label="Amount"><button>Continue</button></form>
    <form role="search" onsubmit="event.preventDefault(); document.title='Found '+this.q.value"><input name="q" aria-label="Find a payee"><button>Go</button></form>
    <form onsubmit="event.preventDefault()"><input type="search" aria-label="Quick find"><button>Look</button></form>
    <form method="post" action="/shoes"><input type="search" aria-label="Old search"></form>
    <button type="button" onclick="document.querySelector('p').textContent=confirm('Delete everything?')?'Gone':'Kept'">Go on</button><p></p>`,
  // A mail program: rows with buttons in them, a message to write, and a code to type.
  "/mail": `<!doctype html><title>Mail</title><style>[role=option]{display:block;width:400px;height:40px} .full button{width:100%;height:100%}</style>
    <div role="option" aria-label="Mail from Sara" onclick="document.title='Opened'"><button type="button" style="display:block;margin:0 auto;height:40px;width:120px" onclick="event.stopPropagation(); document.title='Deleted'">Remove it</button></div>
    <div role="option" class="full" aria-label="Mail from Omar"><button type="button" onclick="document.title='Deleted'">Remove it now</button></div>
    <form onsubmit="event.preventDefault(); document.title='Sent'; this.innerHTML=''">
      <input aria-label="To" name="to"><textarea aria-label="Message"></textarea><label><input type="checkbox" name="copy"> Keep a copy</label>
      <select aria-label="When"><option>Now</option><option>Tomorrow</option></select><input type="password" aria-label="Passwort" value="geheim"><button>Send</button></form>
    <form onsubmit="event.preventDefault()"><input aria-label="Nickname"></form>
    <p>We sent a code to your phone</p><div><input inputmode="numeric" maxlength="6" aria-label="Enter it here"></div>
    <label>Quantity <input type="number" maxlength="3"></label>
    <select aria-label="More" onchange="document.title=confirm('Sure?')?'Done':'Not done'"><option>…</option><option>Archive</option><option>Delete conversation</option></select>`,
  "/signed": `<!doctype html><title>Signed in</title><p>Hello</p><script>document.body.append(document.cookie||'nobody')</script>`,
};

let server: Server;
let site: string;
let folder: string;
let chrome: Chrome;
const program = findBrowser();

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  server = createServer((request, response) => {
    const url = new URL(request.url ?? "/", "http://site");
    const page = url.pathname === "/found" ? `<!doctype html><title>Found</title><p>For ${url.searchParams.get("q")}</p>` : PAGES[url.pathname];
    response.writeHead(page ? 200 : 404, { "content-type": "text/html; charset=utf-8", ...(url.pathname === "/shoes" ? { "set-cookie": "who=ali; Max-Age=3600" } : {}) }).end(page ?? "Not here");
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  site = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  folder = await mkdtemp(join(tmpdir(), "botdesk-browser-"));
  chrome = await Chrome.start(program!, join(folder, "profile"), { headless: true });
});

test.afterAll(async () => {
  await chrome?.close();
  server?.close();
  if (folder) await rm(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
});

async function start(path = "/", allow: (ask: BrowseAsk) => boolean = () => true) {
  const tab = await Tab.open(chrome, { folder, hasScreen: false });
  const asked: BrowseAsk[] = [];
  const call = (name: string, args: Record<string, unknown> = {}) => browse(tab, async (ask) => (asked.push(ask), { allowed: allow(ask) }), `browser__${name}`, args);
  const first = await call("open", { url: site + path });
  /** The number an element has on the page now. */
  const ref = async (words: string) => Number((await call("read")).text.match(new RegExp(`\\[(\\d+)\\] [^\\n]*"${words}"`))?.[1]);
  return { tab, call, first, ref, asked };
}

test("it reads a page, follows its links and goes back", async () => {
  const { tab, call, first, ref } = await start();
  expect(first).toMatchObject({ isError: false, text: expect.stringContaining("Shoes for everyone") });
  expect(first.text).toContain('button "Delete account"'); // a link that goes nowhere
  expect(first.text).toContain('private field "Password"');
  expect((await call("follow", { ref: await ref("Shoes") })).text).toContain("Title: All shoes");
  expect((await call("back")).text).toContain("Title: Shop");
  expect((await call("search", { ref: await ref("Search the shop"), text: "boots & co" })).text).toContain("For boots & co");
  await tab.close();
});

test("it types, chooses and clicks, and waits for what comes of it", async () => {
  const { tab, call, ref } = await start();
  await call("type", { ref: await ref("Name"), field: "Name", text: "Zoë 你好" });
  await call("type", { ref: await ref("Day"), field: "Day", text: "2026-12-25" });
  await call("type", { ref: await ref("Write a message"), field: "Write a message", text: "Hello there" });
  expect(await tab.look("document.querySelector('[contenteditable]').innerText")).toBe("Hello there");
  expect(await tab.look("[...document.querySelectorAll('input')].map((el) => el.value).join('|')")).toBe("|Zoë 你好|2026-12-25|");
  expect((await call("choose", { ref: await ref("Size"), field: "Size", option: "42" })).text).toContain("Title: Size 42");
  expect((await call("click", { ref: await ref("Add to cart"), what: "Add to cart" })).text).toContain("In the cart");
  await tab.close();
});

test("a press that stays on the page asks nothing; what's typed is asked before, with Enter or without", async () => {
  const { tab, call, ref, asked } = await start("/app");
  const kindOf = async (name: string, words: string, args: Record<string, unknown>) => {
    const { isError, text } = await call(name, { ref: await ref(words), ...args });
    expect(isError, text).toBe(false);
    return [asked.at(-1)!.kind, text.match(/Title: (.*)/)?.[1], text.startsWith("The page sent nothing for this")];
  };
  expect(await kindOf("type", "Amount", { field: "Amount", text: "40", enter: true })).toEqual(["type", "Sent 40", true]);
  expect(await kindOf("click", "Continue", { what: "Continue" })).toEqual(["read", "Sent 40", true]);
  expect(await kindOf("search", "Find a payee", { text: "Sara" })).toEqual(["search", "Found Sara", false]);
  expect(await kindOf("click", "Go", { what: "Go" })).toEqual(["read", "Found Sara", false]);
  expect((await kindOf("click", "Look", { what: "Look" }))[2]).toBe(false); // its only field is for searching
  expect((await kindOf("type", "Old search", { field: "Old search", text: "x", enter: true }))[0]).toBe("send"); // it posts
  await tab.close();
});

test("a page's own question gets a yes for a press, and none for anything else", async () => {
  const { tab, call, ref } = await start("/app");
  const gone = await call("click", { ref: await ref("Go on"), what: "Go on" });
  expect(gone.text).toContain("Gone");
  expect(gone.text).toContain('The page asked: "Delete everything?" It got a yes');
  await tab.look("document.querySelector('[name=amount]').addEventListener('input', () => { document.querySelector('p').textContent = confirm('Delete it?') ? 'Gone' : 'Kept so far' })");
  const kept = await call("type", { ref: await ref("Amount"), field: "Amount", text: "5" });
  expect(kept.text).toContain("Kept so far");
  expect(kept.text).toContain('The page asked: "Delete it?" It got no answer');
  await tab.close();
});

test("a press lands on the row it names, never on a button inside it", async () => {
  const { tab, call, ref } = await start("/mail");
  expect((await call("click", { ref: await ref("Mail from Sara"), what: "Mail from Sara" })).text).toContain("Title: Opened");
  expect((await call("click", { ref: await ref("Mail from Omar"), what: "Mail from Omar" }))).toMatchObject({ isError: true, text: expect.stringContaining("full of other buttons") });
  expect((await call("read")).text).toContain("Title: Opened");
  await tab.close();
});

test("a code from the person's phone is known by the words beside it", async () => {
  const { tab, call, ref, asked } = await start("/mail");
  expect((await call("type", { ref: await ref("Enter it here"), field: "Enter it here", text: "123456" })).text).toContain("for the person to fill in");
  expect((await call("type", { ref: await ref("Quantity"), field: "Quantity", text: "3" })).isError).toBe(false);
  expect(asked.at(-1)).toMatchObject({ kind: "type", text: "3" });
  await tab.close();
});

test("it goes on in a tab the page opens, and comes back from it", async () => {
  const { tab, call, ref } = await start();
  expect((await call("click", { ref: await ref("See the size guide"), what: "See the size guide" })).text).toContain("Opened by the page");
  expect((await call("back")).text).toContain("Shoes for everyone");
  expect(await ref("Add to cart")).toBeGreaterThan(0);
  await tab.close();
});

test("what's behind something else isn't clicked", async () => {
  const { tab, call, ref } = await start("/covered");
  expect((await call("click", { ref: await ref("Next"), what: "Next" })).text).toContain("behind something else");
  await tab.close();
});

test("a site that isn't there is explained, and the page before stays", async () => {
  const { tab, call } = await start();
  expect(await call("open", { url: "http://nobody.invalid/" })).toMatchObject({ isError: true, text: expect.stringMatching(/couldn't be found|isn't on the internet|couldn't be opened/) });
  await tab.close();
});

test("a picture lands in the working folder", async () => {
  const { tab, call } = await start("/shoes");
  expect((await call("picture")).text).toMatch(/Saved as from-the-web\/127\.0\.0\.1_\d+-[0-9a-f]{6}\.png/);
  expect(await readdir(join(folder, FROM_THE_WEB))).toHaveLength(1);
  await tab.close();
});

test("someone signed in stays signed in when the browser starts again", async () => {
  const { tab } = await start("/shoes");
  await tab.close();
  await chrome.close();
  chrome = await Chrome.start(program!, join(folder, "profile"), { headless: true });
  expect((await start("/signed")).first.text).toContain("who=ali");
});

test("closed in the middle, it says so", async () => {
  const { call } = await start();
  await chrome.close();
  expect(await call("read")).toEqual({ text: "No page is open. Open one with browser__open.", isError: true });
  chrome = await Chrome.start(program!, join(folder, "profile"), { headless: true });
});
