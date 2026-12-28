import { expect, test } from "@playwright/test";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { program, settle, Sites } from "./browser-site";
import { Holds } from "../../src/local-agents/browser/holds";

/*
 * What a page repeats (ADR 0064), with a real Chrome: just what it had repeated before the bot did anything on that site
 * goes on, but for the time it's sent at, and nobody is asked. All else that it sends by itself is refused, and told once.
 */

const button = (words: string, does: string) => `<button type="button" onclick="${does}">${words}</button>`;
const post = (path: string, body: string) => `fetch('${path}',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(${body})}).catch(()=>0)`;
/** Repeats what's in `now`, and a press that only shows something changes that. */
const changes = (first: string, then: string) => `<title>Changes</title>${button("Show more", `now=${then};document.title='More'`)}<script>let now=${first};const says=()=>${post("/room", "now")};says();setInterval(says,400)</script>`;
const sites = new Sites({
  "/inbox": `<title>Inbox</title>${button("Show more", "document.title='More'")}${button("Archive", post("/here", "{page:'inbox',at:Date.now(),archive:7}"))}${button("Go elsewhere", post("/here", "{page:'sent',at:Date.now()}"))}
    <script>const says=()=>${post("/here", "{page:'inbox',at:Date.now()}")};says();setInterval(says,400)</script>`,
  "/counts": `<title>Counts</title>${button("Show more", "document.title='More'")}<script>let seq=0;setInterval(()=>${post("/count", "{page:'inbox',seq:++seq}")},400)</script>`,
  "/start": changes("{room:4,start:'10:00'}", "{room:4,start:'23:00'}"),
  "/long": changes("{room:4,duration:30}", "{room:4,duration:480}"),
  "/to": changes("{to:1234567890,amount:5}", "{to:1999999999,amount:5}"),
  "/on": changes("{room:4,isPublic:false}", "{room:4,isPublic:true}"),
  "/due": changes("{room:4,due:Date.now()}", "{room:4,due:Date.now()+1000}"),
  // Another file of the same name and size.
  "/file": `<title>File</title>${button("Show more", "what='pay evee';document.title='More'")}<script>let what='pay sara';const says=()=>{const form=new FormData;form.append('doc',new File([what],'a.txt',{type:'text/plain'}));fetch('/room',{method:'POST',body:form}).catch(()=>0)};says();setInterval(says,400)</script>`,
  "/when": `<title>When</title><input aria-label="When"><script>const its=document.querySelector('input');const says=()=>${post("/room", "{at:its.value?Date.parse(its.value):Date.now()}")};says();setInterval(says,400)</script>`,
  "/loads": `<title>Loading</title><p id="out">Loading</p><script>fetch('/api/sync',{method:'POST',body:'{"op":"list"}'}).then(()=>out.textContent='Your mails',()=>out.textContent='No answer')</script>`,
  // What it did as it loaded, a press can do once more, and so can the page itself a while later.
  "/again": `<title>Again</title>${button("Order again", post("/order", "{item:5}"))}${button("Go on", post("/order", "{item:5}"))}${button("Show more", `setTimeout(()=>${post("/order", "{item:5}")},15300)`)}<script>${post("/order", "{item:5}")}</script>`,
  // Begins with the press, and goes on.
  "/live": `<title>Live</title>${button("Show more", `let at=0;setInterval(()=>${post("/live", "{at:Date.now(),seq:++at}")},300)`)}`,
});
test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());
const sends = (asked: { kind: string }[]) => asked.filter(({ kind }) => kind === "send").length;

test("a page that says all the time that it's there goes on with it: no card, and the site opens as before the next time", async () => {
  test.setTimeout(60_000);
  const file = join(sites.profile, "BotDesk held sites.json");
  const address = sites.at("mail.example.com", "/inbox");
  const first = await sites.visit(address, undefined, { holds: new Holds(sites.chrome, file) });
  await settle(1_500);
  expect((await first.use("click", "Show more")).text).toContain("Title: More");
  const before = sites.sent.length;
  await settle(1_500);
  expect(sites.sent.length).toBeGreaterThan(before + 1);
  expect(sends(first.questions())).toBe(0);
  await first.close();
  await settle();
  expect(existsSync(file)).toBe(false); // nothing was refused, so there's nothing to keep
  await sites.again();
  const next = await sites.visit(sites.at("mail.example.com", "/loads"), undefined, { holds: new Holds(sites.chrome, file) });
  expect(next.first.text).toContain("Your mails");
  await next.close();
});

for (const [path, what] of [["/start", "when it starts"], ["/long", "how long it takes"], ["/to", "a number that only looks like a time"], ["/on", "a yes or no"], ["/due", "a time that something is due at, even about now"], ["/file", "a file of the same name and size"], ["/counts", "a counter"]])
  test(`what a page repeats doesn't go on when more is another than its time: ${what}`, async () => {
    const { call, use, questions, close } = await sites.visit(sites.at("room.example.com", path));
    await settle(1_500);
    expect(sites.sent.length).toBeGreaterThan(1);
    const shown = await use("click", "Show more");
    const before = new Set(sites.sent);
    await settle(1_500);
    const later = [shown.text, (await call("read")).text, (await call("read")).text];
    expect(sites.sent.filter((each) => !before.has(each))).toEqual([]);
    // At most one card for all of it, and one line about what goes on after that.
    expect(sends(questions())).toBeLessThanOrEqual(1);
    expect(later.join("\n").match(/nothing was sent/g)).toHaveLength(1);
    await close();
  });

test("nor with a date the bot typed", async () => {
  const { call, refs, close } = await sites.visit(sites.at("when.example.com", "/when"));
  await settle(1_500);
  expect(sites.sent.length).toBeGreaterThan(1);
  const typed = new Date(Date.now() + 60_000).toISOString();
  await call("type", { ref: (await refs("When"))[0], field: "When", text: typed });
  await settle(1_500);
  expect(sites.sent.filter((each) => each.includes(String(Date.parse(typed))))).toEqual([]);
  await close();
});

test("the same address with one field more, or another word in it, is the bot's", async () => {
  const { use, card, close } = await sites.visit(sites.at("mail.example.org", "/inbox"), ({ kind }) => kind !== "send");
  await settle(1_500);
  await use("click", "Archive");
  expect(card()).toEqual(["POST /here", "page: inbox", expect.stringMatching(/^at: \d+$/), "archive: 7"]);
  await use("click", "Go elsewhere");
  expect(card()).toEqual(["POST /here", "page: sent", expect.stringMatching(/^at: \d+$/)]);
  expect(sites.sent.filter((each) => /archive|sent/.test(each))).toEqual([]);
  await close();
});

for (const [words, host] of [["Order again", "mail.example.net"], ["Go on", "goes.example.net"]])
  test(`what a page did once as it loaded is asked about when a press does it again: ${words}`, async () => {
    const { use, card, close } = await sites.visit(sites.at(host, "/again"), ({ kind }) => kind !== "send");
    await use("click", words);
    expect(card()).toEqual(["POST /order", "item: 5"]);
    expect(sites.sent).toEqual(['POST /order {"item":5}']); // the one from before
    await close();
  });

test("nor does it go by itself, a while after the press", async () => {
  test.setTimeout(60_000);
  const { call, use, questions, close } = await sites.visit(sites.at("waits.example.net", "/again"));
  await use("click", "Show more");
  await settle(17_000);
  expect(sites.sent).toEqual(['POST /order {"item":5}']);
  expect((await call("read")).text).toContain("nothing was sent");
  expect(sends(questions())).toBe(0);
  await close();
});

test("one that begins with the press is one card, and after a yes the rest of it is the page's own idea", async () => {
  test.setTimeout(60_000);
  const { use, questions, close } = await sites.visit(sites.at("live.example.net", "/live"));
  await use("click", "Show more");
  expect(sends(questions())).toBe(1);
  const before = sites.sent.length;
  await settle(1_500);
  expect(sites.sent).toHaveLength(before);
  await close();
});
