import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { program, settle, Sites } from "./browser-site";
import { Holds } from "../../src/local-agents/browser/holds";

/*
 * What a page says all the time (ADR 0064), with a real Chrome: when it began before the bot did anything on that site it's
 * none of the bot's doing. It goes on, nobody is asked, and the site opens as before the next time. All else is the bot's.
 */

const button = (words: string, does: string) => `<button type="button" onclick="${does}">${words}</button>`;
const post = (path: string, body: string) => `fetch('${path}',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(${body})}).catch(()=>0)`;
const sites = new Sites({
  "/inbox": `<title>Inbox</title>${button("Show more", "document.title='More'")}${button("Archive", `seq++;${post("/here", "{page:'inbox',at:Date.now(),seq,archive:7}")}`)}${button("Go elsewhere", post("/here", "{page:'sent',at:Date.now(),seq:++seq}"))}
    <script>let seq=0;const says=()=>${post("/here", "{page:'inbox',at:Date.now(),seq:++seq}")};says();setInterval(says,400)</script>`,
  "/loads": `<title>Loading</title><p id="out">Loading</p><script>fetch('/api/sync',{method:'POST',body:'{"op":"list"}'}).then(()=>out.textContent='Your mails',()=>out.textContent='No answer')</script>`,
  // What it did as it loaded, a press can do once more.
  "/again": `<title>Again</title>${button("Order again", post("/order", "{item:5}"))}${button("Go on", post("/order", "{item:5}"))}<script>${post("/order", "{item:5}")}</script>`,
  // Begins with the press, and goes on.
  "/live": `<title>Live</title>${button("Show more", `setInterval(()=>${post("/live", "{at:Date.now()}")},300)`)}`,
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
  await settle(1_000);
  expect((await first.use("click", "Show more")).text).toContain("Title: More");
  const before = sites.sent.length;
  await settle(1_500);
  expect(sites.sent.length).toBeGreaterThan(before + 1);
  expect(sends(first.questions())).toBe(0);
  await first.close();
  await settle();
  expect(() => readFileSync(file, "utf8")).toThrow(); // nothing was refused, so there's nothing to keep
  await sites.again();
  const next = await sites.visit(sites.at("mail.example.com", "/loads"), undefined, { holds: new Holds(sites.chrome, file) });
  expect(next.first.text).toContain("Your mails");
  await next.close();
});

test("the same address with one field more, or another word in it, is the bot's", async () => {
  const { use, card, close } = await sites.visit(sites.at("mail.example.org", "/inbox"), ({ kind }) => kind !== "send");
  await settle(1_000);
  await use("click", "Archive");
  expect(card()).toEqual(["POST /here", "page: inbox", expect.stringMatching(/^at: \d+$/), expect.stringMatching(/^seq: \d+$/), "archive: 7"]);
  await use("click", "Go elsewhere");
  expect(card()).toEqual(["POST /here", "page: sent", expect.stringMatching(/^at: \d+$/), expect.stringMatching(/^seq: \d+$/)]);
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
