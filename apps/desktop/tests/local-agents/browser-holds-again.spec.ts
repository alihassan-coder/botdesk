import { expect, test } from "@playwright/test";
import { program, settle, Sites } from "./browser-site";
import { Holds, type Again, type AskAgain } from "../../src/local-agents/browser/holds";
import type { Tab } from "../../src/local-agents/browser/window";

/*
 * After a no (ADR 0064): what was refused never goes by itself, whoever clicked. The person is asked over the window, by
 * the app and not the page, or with the bot's next step where there's no window. With a real Chrome.
 */

const button = (words: string, top: number, does: string) => `<button type="button" style="position:absolute;left:20px;top:${top}px;width:200px;height:40px" onclick="${does}">${words}</button>`;
const sites = new Sites({
  // Tries again whatever is clicked, and counts how often it did.
  "/tries": `<title>Tries</title>${button("Remove", 20, "left=true;flush()")}${button("Settings", 80, "flush()")}${button("Remove another", 140, "send(8)")}
    <script>let left=false,tries=0;const send=(id)=>fetch('/remove',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({id,tries:++tries})}).then(()=>document.title='Removed '+id,()=>document.title='Kept');const flush=()=>left&&send(7)</script>`,
  // Tries once more by itself a moment after it didn't get through, like many libraries do.
  "/retries": `<title>Retries</title>${button("Order", 20, "order(0)")}${button("Edit the cart", 80, "0")}
    <script>const order=(n)=>fetch('/order',{method:'POST',body:'item=5'}).then(()=>document.title='Ordered',()=>n<1&&setTimeout(()=>order(n+1),500))</script>`,
  "/opens-it": `<title>Opens it</title>${button("Unsubscribe", 20, "go()")}${button("Settings", 80, "go()")}<script>const go=()=>fetch('/unsubscribe?list=5').then(()=>document.title='Gone',()=>document.title='Still in')</script>`,
});
test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());

/** The person presses at this height of the page. */
async function presses(tab: Tab, top: number): Promise<void> {
  for (const type of ["mousePressed", "mouseReleased"]) await tab["send"]("Input.dispatchMouseEvent", { type, x: 100, y: top + 20, button: "left", clickCount: 1 });
}
/** What the app asks over the window, and what's answered to it. */
function overTheWindow(answer: (question: Again, gone: AbortSignal) => boolean | Promise<boolean>) {
  const asked: Again[] = [];
  const asks: AskAgain = async (question, gone) => (asked.push(question), await answer(question, gone));
  return { asked, holds: () => new Holds(sites.chrome, null, asks) };
}
const saysNo = ({ kind }: { kind: string }) => kind !== "send";

test("after a no, whatever the person clicks brings up a question over the window, and only a yes to that lets just that go", async () => {
  let isYes = false;
  const { asked, holds } = overTheWindow(() => isYes);
  const { tab, use, close } = await sites.visit(sites.at("one.example.com", "/tries"), saysNo, { holds: holds() });
  expect((await use("click", "Remove")).text).toContain("It wasn't sent");
  await settle(3_200); // until then what the page sends counts as the bot's
  await presses(tab, 80); // "Settings"
  await expect.poll(() => asked.length).toBe(1);
  expect(asked[0]).toMatchObject({ before: "this", what: `POST one.example.com:${sites.port}/remove`, sending: { fields: [{ label: "id", value: "7" }, { label: "tries", value: "2" }] } });
  // The page keeps trying: no second question until they really press again.
  for (let tried = 0; tried < 3; tried++) await tab.look("0"), await tab["send"]("Runtime.evaluate", { expression: "flush()" });
  await settle();
  expect(asked).toHaveLength(1);
  expect(sites.sent).toEqual([]);
  // What nobody said no to is theirs, and goes.
  await presses(tab, 140);
  await expect.poll(() => sites.sent.length).toBe(1);
  expect(sites.sent[0]).toContain('"id":8');
  isYes = true;
  await presses(tab, 20);
  await expect.poll(() => sites.sent.length).toBe(2);
  expect(sites.sent[1]).toContain('"id":7');
  expect(asked).toHaveLength(2);
  // The no is over with that.
  await presses(tab, 20);
  await expect.poll(() => sites.sent.length).toBe(3);
  expect(asked).toHaveLength(2);
  await close();
});

test("one question at a time; it ends when the tab closes, and then nothing is sent", async () => {
  let isGone = false;
  const { asked, holds } = overTheWindow((_, gone) => new Promise((resolve) => gone.addEventListener("abort", () => (isGone = true, resolve(true)))));
  const { tab, use, close } = await sites.visit(sites.at("two.example.com", "/tries"), saysNo, { holds: holds() });
  await use("click", "Remove");
  await settle(3_200);
  for (const top of [80, 20, 80]) await presses(tab, top), await settle(200);
  expect(asked).toHaveLength(1);
  await close();
  await expect.poll(() => isGone).toBe(true);
  await settle();
  expect(sites.sent).toEqual([]);
});

test("where nobody sees a window, it waits for the bot's next step and comes as a card that says so", async () => {
  let isYes = false;
  const { tab, call, use, questions, card, close } = await sites.visit(sites.at("three.example.com", "/tries"), ({ kind }) => kind !== "send" || isYes);
  await use("click", "Remove");
  expect(questions().at(-1)!.refused_before).toBeUndefined();
  await settle(3_200);
  for (const top of [80, 80]) await presses(tab, top);
  await settle();
  expect(sites.sent).toEqual([]);
  isYes = true;
  tab.begins("their next message");
  await call("read");
  expect(questions().at(-1)).toMatchObject({ kind: "send", refused_before: "this" });
  expect(card()).toEqual(["POST /remove", "id: 7", "tries: 3"]); // the last of the two
  expect(sites.sent).toEqual(['POST /remove {"id":7,"tries":3}']);
  await close();
});

test("the bot presses something else, and the page tries again for that: the card says that someone said no before", async () => {
  const { use, questions, card, close } = await sites.visit(sites.at("four.example.com", "/tries"), saysNo);
  await use("click", "Remove");
  await use("click", "Settings");
  expect(card()).toEqual(["POST /remove", "id: 7", "tries: 2"]);
  expect(questions().map(({ refused_before }) => refused_before)).toEqual([undefined, "this"]);
  await use("click", "Remove another");
  expect(questions().at(-1)!.refused_before).toBeUndefined();
  expect(sites.sent).toEqual([]);
  await close();
});

test("a card waits, and the person clicks something else: the page's own second try doesn't take that for a yes", async () => {
  const { asked, holds } = overTheWindow(() => false);
  let isPressed = false;
  const { use, close } = await sites.visit(sites.at("five.example.com", "/retries"), async ({ kind }, tab) => {
    if (kind !== "send" || isPressed) return true;
    isPressed = true;
    await settle(3_200);
    await presses(tab, 80); // "Edit the cart"
    await settle(1_500);
    return true;
  }, { holds: holds() });
  expect((await use("click", "Order")).text).toContain("you sent nothing");
  expect(sites.sent).toEqual([]);
  expect(asked.map(({ before }) => before)).toEqual(["open"]);
  await close();
});

test("an address that does something by being asked for: a no lasts there too", async () => {
  const { asked, holds } = overTheWindow(() => false);
  const { tab, use, close } = await sites.visit(sites.at("six.example.com", "/opens-it"), saysNo, { holds: holds() });
  await use("click", "Unsubscribe");
  await tab["send"]("Runtime.evaluate", { expression: "go()" });
  await settle(3_200);
  await presses(tab, 80);
  await expect.poll(() => asked.length).toBe(1);
  await settle();
  expect(sites.sent).toEqual([]);
  await close();
});
