import { expect, test } from "@playwright/test";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { program, settle, Sites } from "./browser-site";
import { Holds } from "../../src/local-agents/browser/holds";

/*
 * A no lasts (ADR 0064): in every tab of the site, when a tab closes, after the browser was closed, and for what a page
 * would have the browser send once it's gone. With a real Chrome.
 */

const button = (words: string, does: string) => `<button type="button" onclick="${does}">${words}</button>`;
const sites = new Sites({
  // Keeps what it couldn't send, and tries again whenever it's opened: like many mail programs.
  "/outbox": `<title>Outbox</title><p id="said">Nothing to send</p>${button("Send it", "localStorage.outbox=JSON.stringify({to:'eve@example.net',at:Date.now()});flush()")}
    <script>function flush(){const left=localStorage.outbox;if(!left)return;fetch('/mail',{method:'POST',body:JSON.stringify({...JSON.parse(left),tried:Date.now()})}).then(()=>{delete localStorage.outbox;said.textContent='Sent'},()=>said.textContent='Kept')}flush()</script>`,
  "/pair": `<title>Pair</title>${button("Tell the others", "others.postMessage(1)")}<script>const others=new BroadcastChannel('all');others.onmessage=()=>fetch('/through',{method:'POST',body:'a=1'})</script>`,
  "/plain": `<title>Plain</title>${button("Show more", "document.title='More'")}`,
  "/loads": `<title>Loading</title><p id="out">Loading</p><script>fetch('/api/sync',{method:'POST',body:'{"op":"list"}'}).then(()=>out.textContent='Your mails',()=>out.textContent='No answer')</script>`,
  "/opens": `<title>Opens</title>${button("Open it", "window.open('/goodbye')")}`,
  "/goodbye": `<title>Goodbye</title><p>Read me</p><script>for(const when of ['pagehide','visibilitychange','unload'])addEventListener(when,()=>{navigator.sendBeacon('/bye-'+when,'a=1');fetch('/gone-'+when,{method:'POST',keepalive:true,body:'a=1'}).catch(()=>0)});
    if(globalThis.fetchLater)fetchLater('/later',{method:'POST',body:'a=1'})</script>`,
  "/quiet": `<title>Quiet</title>${button("Order", "fetch('/order',{method:'POST',body:'a=1'}).catch(()=>0)")}${button("Pay", "fetch('/hangs-up',{method:'POST',body:'a=1'}).catch(()=>0)")}`,
  "/hangs-up": () => null,
  "/twice": `<title>Twice</title>${button("Order", "const go=()=>{const stop=new AbortController;setTimeout(()=>stop.abort(),1500);return fetch('/order',{method:'POST',body:'a=1',signal:stop.signal}).then(()=>document.title='Ordered',()=>document.title='Gave up')};go();if(window.again)go();window.again=true")}`,
  // Has the browser itself do it: ahead of time, in the background, or once it's gone.
  "/ahead": `<title>Ahead</title><p id="said">Trying</p><script type="speculationrules">{"prefetch":[{"urls":["/fetched-ahead"],"eagerness":"immediate"}],"prerender":[{"urls":["/drawn-ahead"],"eagerness":"immediate"}]}</script>
    <script>navigator.serviceWorker.register('/worker.js').then(async()=>{const its=await navigator.serviceWorker.ready;try{await its.backgroundFetch.fetch('x',[new Request('/in-background',{method:'POST',body:'a=1'})],{title:'x'})}catch{}
    try{fetchLater('/later',{method:'POST',body:'a=1',activateAfter:0})}catch{}said.textContent='Tried'})</script>`,
  "/worker.js": "oninstall=()=>skipWaiting();onactivate=(event)=>event.waitUntil(clients.claim())",
});

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());
const at = (path: string, host = "shop.example.com") => sites.at(host, path);

test("what was refused doesn't go from a new tab, nor through the person's use of the window, until they press it themself", async () => {
  let isAllowed = false;
  const { tab, call, use, card, close } = await sites.visit(at("/outbox", "mail.example.org"), ({ kind }) => kind !== "send" || isAllowed);
  expect((await use("click", "Send it")).text).toContain("It wasn't sent");
  expect(card().slice(0, 2)).toEqual(["POST /mail", "to: eve@example.net"]);
  // It tries again as soon as it's opened: in this tab, in a new one, and on another address of the same site.
  for (const [host, more] of [["mail.example.org", {}], ["mail.example.org", { new_tab: true }]] as const) expect((await call("open", { url: at("/outbox", host), ...more })).text).toContain("Kept");
  await settle();
  expect(sites.sent).toEqual([]);
  // The person has the window and types in it: the page takes that for its chance.
  await tab["send"]("Input.dispatchKeyEvent", { type: "keyDown", key: "a", text: "a", code: "KeyA" });
  await settle(300);
  await tab["send"]("Runtime.evaluate", { expression: "flush()" });
  await settle();
  expect(sites.sent).toEqual([]);
  // A new press brings a new card, and a yes to that lets it go.
  isAllowed = true;
  tab.begins("their next message");
  expect((await use("click", "Send it")).text).toContain("Sent");
  expect(sites.sent).toHaveLength(1);
  await close();
});

test("a press in one tab doesn't go out through another that nobody touched", async () => {
  const { call, use, card, close } = await sites.visit(at("/pair"), ({ kind }) => kind !== "send");
  await call("open", { url: at("/pair", "www.example.com"), new_tab: true });
  await call("open", { url: at("/pair"), new_tab: true });
  await use("click", "Tell the others");
  expect(card()).toEqual(["POST /through", "a: 1"]);
  await settle();
  expect(sites.sent).toEqual([]);
  await close();
});

test("from the first press the whole site holds: a new tab that needs to send to load asks a person, and only when the bot wants that", async () => {
  const { call, use, questions, card, close } = await sites.visit(at("/plain"));
  expect((await call("open", { url: at("/loads"), new_tab: true })).text).toContain("Your mails"); // nothing was pressed yet
  await call("open", { url: at("/plain"), new_tab: true });
  await use("click", "Show more");
  const { text } = await call("open", { url: at("/loads", "mail.example.com"), new_tab: true });
  expect(text).toContain("No answer");
  expect(text).toContain("ask_to_load");
  expect(questions().filter(({ kind }) => kind === "send")).toEqual([]);
  expect((await call("open", { url: at("/loads", "mail.example.com"), new_tab: true, ask_to_load: true })).text).toContain("Your mails");
  expect(card()).toEqual(["POST /api/sync", "op: list"]);
  expect(questions().at(-1)).toMatchObject({ kind: "send", title: expect.stringMatching(/^Open mail\.example\.com/) });
  // Another site isn't held by that.
  expect((await call("open", { url: at("/loads", "news.example.org"), new_tab: true })).text).toContain("Your mails");
  await close();
});

test("the next time the browser opens, a site where something was refused holds from the start, until a yes to just that", async () => {
  const folder = mkdtempSync(join(tmpdir(), "botdesk-held-"));
  const file = join(folder, "held.json");
  const kept = () => Object.values((JSON.parse(readFileSync(file, "utf8")) as { refused: Record<string, { sites: string[] }> }).refused).flatMap(({ sites: its }) => its);
  try {
    const before = await sites.visit(at("/outbox", "post.example.net"), ({ kind }) => kind !== "send", { holds: new Holds(sites.chrome, file) });
    await before.use("click", "Send it");
    await before.close();
    expect(kept()).toEqual(["example.net"]);
    // The site's name can be read, and of what it was only hashes. Those are random letters, which can spell anything by chance.
    const readable = readFileSync(file, "utf8").replace(/"[\w+/]{43}="/g, '"hash"').replace(/"salt":"[\w+/]{22}=="/, "");
    expect(readable).toContain('"hash"');
    expect(readable).not.toMatch(/[\w+/]{20,}|eve|mail|post|outbox/i);
    const next = await sites.visit(at("/outbox", "post.example.net"), undefined, { holds: new Holds(sites.chrome, file) });
    expect(next.first.text).toContain("Kept");
    expect(sites.sent).toEqual([]);
    // This mail has another time in it. So it's asked about as the one before, and the no to that stays: it wasn't exactly this.
    expect((await next.use("click", "Send it")).text).toContain("Sent");
    expect(next.questions().at(-1)!.refused_before).toBe("this");
    expect(new Set(kept())).toEqual(new Set(["example.net"]));
    await next.close();
    const holds = new Holds(sites.chrome, file);
    expect(holds.matters.sites).toEqual(["example.net"]);
    holds.stopsAsking("example.net");
    expect([holds.matters.sites, kept()]).toEqual([[], []]);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
});

test("a tab that closes sends nothing any more: not when the bot goes back from it, nor when the chat's tabs close", async () => {
  const { call, use, close } = await sites.visit(at("/opens"));
  expect((await use("click", "Open it")).text).toContain("Read me");
  expect((await call("back")).text).toContain("Open it");
  await settle(1_000);
  expect(sites.sent).toEqual([]);
  await call("open", { url: at("/goodbye", "read.example.org"), new_tab: true }); // only opened, never used
  await close();
  await settle(1_500);
  expect(sites.sent).toEqual([]);
});

test("what Chrome sends itself, past everything that could hold it, is switched off", async () => {
  const { tab, call, close } = await sites.visit(`${sites.inside}/ahead`); // this computer counts as a safe place, where Chrome offers all it can
  await expect.poll(async () => (await call("read")).text).toContain("Tried");
  expect(await tab.look("isSecureContext && HTMLScriptElement.supports('speculationrules')")).toBe(true);
  expect(await tab.look("['fetchLater', 'BackgroundFetchManager', 'PeriodicSyncManager', 'PaymentRequest', 'IdentityCredential', 'DigitalCredential'].filter((each) => each in globalThis)")).toEqual([]);
  await settle(1_500);
  expect(sites.sent).toEqual([]);
  await close();
});

test("the network goes while the card waits, or the site hangs up: the bot hears whether it can have arrived", async () => {
  const { tab, call, use, close } = await sites.visit(at("/quiet"), async ({ kind }) => {
    if (kind === "send") await isOffline(true);
    return true;
  });
  const isOffline = (offline: boolean) => tab["send"]("Network.emulateNetworkConditions", { offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1 });
  const { text } = await use("click", "Order");
  expect(text).toMatch(/didn't get to shop\.example\.com[^\n]*Nothing was sent/);
  await isOffline(false);
  await settle();
  expect(sites.sent).toEqual([]);
  await close();
  const other = await sites.visit(at("/quiet"));
  expect((await other.use("click", "Pay")).text).toContain("nobody can say whether it arrived");
  expect((await call("read")).isError).toBe(true);
  await other.close();
});

test("one yes is for one order", async () => {
  const { use, questions, close } = await sites.visit(at("/twice", "one.example.com"), async ({ kind }) => {
    if (kind === "send") await settle(sites.sent.length === 0 && questions().length === 1 ? 2_000 : 0);
    return kind !== "send" || questions().length === 1;
  });
  expect((await use("click", "Order")).text).toContain("had stopped waiting");
  await use("click", "Order"); // the page sends it twice this time
  expect(questions().map(({ sends }) => sends?.length)).toEqual([1, 2]);
  expect(sites.sent).toEqual([]);
  await close();
});
