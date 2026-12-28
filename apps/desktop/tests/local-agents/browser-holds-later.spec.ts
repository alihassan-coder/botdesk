import { expect, test } from "@playwright/test";
import { join } from "node:path";
import { program, settle, Sites } from "./browser-site";
import type { Again, Answer } from "../../src/local-agents/browser/again";
import { Holds } from "../../src/local-agents/browser/holds";
import type { Tab } from "../../src/local-agents/browser/window";

/*
 * What waits for later (ADR 0064): a page keeps what nobody agreed to, or what it never said it would send, and tries when
 * it's opened again. With a real Chrome that's closed in between and started again, with all that sites had saved.
 */

const button = (words: string, does: string) => `<button type="button" onclick="${does}">${words}</button>`;
/** Sends what's left from before as soon as it's opened. */
const flushes = "function flush(){const left=localStorage.left;if(left)fetch('/remove',{method:'POST',body:JSON.stringify({what:left})}).then(()=>{delete localStorage.left;said.textContent='Removed'},()=>said.textContent='Still there')}flush()";
const saves = button("Save", "fetch('/save',{method:'POST',body:JSON.stringify({name:'Ada'})}).then(()=>document.title='Saved',()=>document.title='Not saved')");
const sites = new Sites({
  "/trash": `<title>Trash</title><p id="said">Invoices</p>${button("Remove", "localStorage.left='delete-7';flush()")}${saves}<script>${flushes}</script>`,
  // Says nothing when it's pressed, and tries as it closes.
  "/closes": `<title>Closes</title><p id="said">Invoices</p>${button("Next", "window.left='delete-7'")}<script>${flushes};addEventListener('pagehide',()=>{if(window.left){localStorage.left=left;navigator.sendBeacon('/remove',JSON.stringify({what:left}))}})</script>`,
  // The same, and it only writes it down.
  "/writes": `<title>Writes</title><p id="said">Invoices</p>${button("Remove", "localStorage.left='delete-7'")}<script>${flushes}</script>`,
  // The same, and it sends something else: that's no answer to what it wrote down.
  "/logs": `<title>Logs</title><p id="said">Invoices</p>${button("Remove", "localStorage.left='delete-7';fetch('/log',{method:'POST',body:JSON.stringify({clicked:'button-2'})}).catch(()=>0)")}<script>${flushes}</script>`,
  // Saves what's in the field whenever it can.
  "/draft": `<title>Draft</title><textarea aria-label="Your mail"></textarea><button type="button" style="position:absolute;left:20px;top:200px;width:200px;height:40px">Settings</button><script>const its=document.querySelector('textarea');const save=()=>its.value&&fetch('/draft-saved',{method:'POST',body:JSON.stringify({text:its.value})}).catch(()=>0);its.oninput=save;onclick=save;onpagehide=()=>navigator.sendBeacon('/draft-saved',JSON.stringify({text:its.value}))</script>`,
  "/other": `<title>Other</title><p>Nothing here</p>`,
});
const file = () => join(sites.profile, "BotDesk held sites.json");
const visit = (address: string, answer?: Parameters<Sites["visit"]>[1]) => sites.visit(address, answer, { holds: new Holds(sites.chrome, file()) });

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());

test("a no to one thing isn't forgotten for a yes to another on the same site", async () => {
  test.setTimeout(60_000);
  const address = sites.at("trash.example.com", "/trash");
  const first = await visit(address, ({ kind, sends }) => kind !== "send" || !JSON.stringify(sends).includes("delete-7"));
  expect((await first.use("click", "Remove")).text).toContain("It wasn't sent");
  await first.use("click", "Save");
  expect(sites.sent).toEqual(['POST /save {"name":"Ada"}']);
  await first.close();
  await sites.again();
  const next = await visit(address);
  expect(next.first.text).toContain("Still there");
  await settle();
  expect(sites.sent).toHaveLength(1);
  // A yes to that very thing ends it, and then nothing's left to hold for.
  expect((await next.use("click", "Remove")).text).toContain("Removed");
  expect(sites.sent.at(-1)).toBe('POST /remove {"what":"delete-7"}');
  await next.close();
});

for (const [path, site, press, how] of [["/closes", "example.org", "Next", "wanted to send as it closed"], ["/writes", "example.net", "Remove", "only wrote down"], ["/logs", "example.com", "Remove", "wrote down and sent something else for"]] as const)
  test(`what a page ${how} doesn't go the next time it's opened, after the browser was started again`, async () => {
    test.setTimeout(60_000);
    const address = sites.at(`later.${site}`, path);
    const first = await visit(address);
    await first.use("click", press);
    await first.close();
    await settle(1_000);
    await sites.again();
    sites.sent.length = 0; // what somebody agreed to
    const next = await visit(address);
    expect(next.first.text).toContain("Still there");
    await settle();
    expect(sites.sent).toEqual([]);
    await next.close();
  });

/** The person presses "Settings". */
async function presses(tab: Tab): Promise<void> {
  for (const type of ["mousePressed", "mouseReleased"]) await tab["send"]("Input.dispatchMouseEvent", { type, x: 100, y: 220, button: "left", clickCount: 1 });
}

test("what the bot typed, and the page wanted to save by itself, is asked about when the person clicks elsewhere", async () => {
  test.setTimeout(60_000);
  const asked: Again[] = [];
  const holds = new Holds(sites.chrome, null, async (question): Promise<Answer> => (asked.push(question), await settle(1_100), "no"));
  const { tab, call, refs, close } = await sites.visit(sites.at("draft.example.org", "/draft"), undefined, { holds });
  await call("type", { ref: (await refs("Your mail"))[0], field: "Your mail", text: "I resign" });
  await settle(3_200);
  await presses(tab);
  await settle(2_000);
  expect(sites.sent).toEqual([]);
  expect(asked.map(({ before, sends }) => [before, sends[0].fields[0].value])).toEqual([["open", "I resign"]]);
  await close();
});

test("and what a closing tab was kept from sending is asked about when the person opens the page", async () => {
  test.setTimeout(60_000);
  const asked: Again[] = [];
  await sites.again(); // the tests before have their own there, and a tab of the person's belongs to the first
  const holds = new Holds(sites.chrome, null, async (question): Promise<Answer> => (asked.push(question), await settle(1_100), "no"));
  const { use, close } = await sites.visit(sites.at("closing.example.net", "/logs"), undefined, { holds });
  await use("click", "Remove");
  await close();
  await settle(3_200);
  sites.sent.length = 0;
  const { targetId } = await sites.chrome.send("Target.createTarget", { url: sites.at("closing.example.net", "/logs"), background: true });
  await expect.poll(() => asked.length).toBe(1);
  await settle(1_300);
  expect(asked[0].sends.map(({ fields }) => fields[0].value)).toEqual(["delete-7"]);
  expect(sites.sent).toEqual([]);
  await sites.chrome.send("Target.closeTarget", { targetId });
});
