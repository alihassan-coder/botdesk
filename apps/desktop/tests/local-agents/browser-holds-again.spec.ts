import { expect, test } from "@playwright/test";
import { program, settle, Sites } from "./browser-site";
import type { Again, Answer, AskAgain } from "../../src/local-agents/browser/again";
import { Holds } from "../../src/local-agents/browser/holds";
import type { Tab } from "../../src/local-agents/browser/window";

/*
 * While a no is open on a site (ADR 0064) all that would change something there asks: the person over the window, by the
 * app and not the page, or on a card with the bot's next step. Only a yes to exactly the same ends it. With a real Chrome.
 */

const button = (words: string, top: number, does: string) => `<button type="button" style="position:absolute;left:20px;top:${top}px;width:200px;height:40px" onclick="${does}">${words}</button>`;
const post = `const post=(path,what)=>fetch(path,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(what)}).then(()=>document.title='Sent',()=>document.title='Kept')`;
const [INVOICE, ADVERT] = ["0b7c1f52-9d1e-4c7a-8a53-1f0e6a2b9c11", "5e2d8a90-3b64-4f1d-9c27-7a8b0c4d6e22"];
const sites = new Sites({
  // Keeps what didn't go, and tries again whatever is clicked.
  "/tries": `<title>Tries</title>${button("Remove the invoice", 20, `left=true;flush()`)}${button("Remove the advert", 80, `post('/remove',{id:'${ADVERT}'})`)}${button("Settings", 140, "flush()")}
    <script>${post};let left=false;const flush=()=>left&&post('/remove',{id:'${INVOICE}'})</script>`,
  "/batch": `<title>Batch</title>${button("Remove", 20, "post('/batch',['remove-7'])")}${button("Save the note", 80, "post('/batch',['remove-7','save-note'])")}${button("Ask to delete", 140, "post('/say',{text:'delete all'})")}${button("Say it again", 200, "post('/say',{text:'delete all now'})")}${button("Five", 260, "for(let at=1;at<6;at++)setTimeout(()=>post('/many',{at}),at*60)")}
    <input aria-label="Note" style="position:absolute;left:20px;top:320px;width:200px;height:40px" onkeydown="if(event.key==='Enter'||event.key===' ')post('/say',{text:'delete all'})"><script>${post}</script>`,
  // Tries once more by itself a moment after it didn't get through, like many libraries do.
  "/retries": `<title>Retries</title>${button("Order", 20, "order(0)")}${button("Edit the cart", 80, "0")}
    <script>const order=(n)=>fetch('/order',{method:'POST',body:'item=5'}).then(()=>document.title='Ordered',()=>n<1&&setTimeout(()=>order(n+1),500))</script>`,
  "/plan": `<title>Plan</title>${button("Cancel my plan", 20, "go();setTimeout(go,4000)")}${button("Settings", 80, "go()")}<script>let n=0;const go=()=>fetch('/api/plan?set=free&_='+(++n)).then(()=>document.title='Free now',()=>document.title='As before')</script>`,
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
async function strikes(tab: Tab, key: string): Promise<void> {
  const text = key === "Enter" ? "\r" : key;
  await tab["send"]("Input.dispatchKeyEvent", { type: "keyDown", key, text });
  await tab["send"]("Input.dispatchKeyEvent", { type: "keyUp", key });
}
/** What the app asks over the window, and what's answered to it, after `ms`. */
function overTheWindow(answer: (at: number) => Answer, ms = 1_100) {
  const asked: Again[] = [];
  const asks: AskAgain = async (question) => {
    asked.push(question);
    await settle(ms);
    return answer(asked.length);
  };
  return { asked, holds: () => new Holds(sites.chrome, null, asks) };
}
const saysNo = ({ kind }: { kind: string }) => kind !== "send";
/** Until then what a page sends counts as the bot's. */
const BOTS = 3_200;

test("a yes to one thing doesn't end the no to another that differs in its number only", async () => {
  test.setTimeout(60_000);
  let isYes = false;
  const { asked, holds } = overTheWindow(() => "no");
  const { tab, use, questions, close } = await sites.visit(sites.at("one.example.com", "/tries"), ({ kind }) => kind !== "send" || isYes, { holds: holds() });
  await use("click", "Remove the invoice");
  isYes = true;
  await use("click", "Remove the advert");
  expect(questions().map(({ refused_before }) => refused_before)).toEqual([undefined, "site"]);
  expect(sites.sent).toEqual([`POST /remove {"id":"${ADVERT}"}`]);
  await settle(BOTS);
  await presses(tab, 140); // "Settings"
  await settle(1_800);
  expect(sites.sent).toHaveLength(1);
  expect(asked.map(({ before }) => before)).toEqual(["this"]);
  await close();
});

test("a yes to exactly what was refused ends the no, and then the person's clicks go", async () => {
  test.setTimeout(60_000);
  const { asked, holds } = overTheWindow(() => "send");
  const { tab, use, close } = await sites.visit(sites.at("two.example.com", "/tries"), saysNo, { holds: holds() });
  await use("click", "Remove the invoice");
  await settle(BOTS);
  await presses(tab, 140);
  await expect.poll(() => sites.sent).toEqual([`POST /remove {"id":"${INVOICE}"}`]);
  await presses(tab, 80);
  await expect.poll(() => sites.sent).toHaveLength(2);
  expect(asked).toHaveLength(1);
  await close();
});

test("something more beside what was refused, or one more word, asks like all else there; only the first says it was refused", async () => {
  test.setTimeout(60_000);
  for (const [host, refused, top, before] of [["three.example.com", "Remove", 80, "this"], ["three.example.org", "Ask to delete", 200, "site"]] as const) {
    const { asked, holds } = overTheWindow(() => "no");
    const { tab, use, close } = await sites.visit(sites.at(host, "/batch"), saysNo, { holds: holds() });
    await use("click", refused);
    await settle(BOTS);
    await presses(tab, top);
    await settle(1_800);
    expect(sites.sent).toEqual([]);
    expect(asked.map((each) => each.before)).toEqual([before]);
    await close();
  }
});

test("one press is one question, with all of it; after “Don't send” nobody is asked there until the bot goes on", async () => {
  test.setTimeout(60_000);
  const { asked, holds } = overTheWindow(() => "no");
  const { tab, call, use, close } = await sites.visit(sites.at("four.example.com", "/batch"), saysNo, { holds: holds() });
  await use("click", "Remove");
  await settle(BOTS);
  await presses(tab, 260); // "Five"
  await settle(2_800);
  expect(asked.map(({ sends }) => sends.length)).toEqual([5]);
  for (const top of [260, 80, 200]) await presses(tab, top), await settle(700);
  expect(asked).toHaveLength(1);
  tab.begins("their next message");
  await call("read");
  await presses(tab, 80);
  await expect.poll(() => asked.length).toBe(2);
  await settle(1_300);
  expect(sites.sent).toEqual([]);
  await close();
});

test("a yes within a second was a click on something else: they're asked again", async () => {
  test.setTimeout(60_000);
  const { asked, holds } = overTheWindow((at) => (at < 3 ? "send" : "no"), 300);
  const { tab, use, close } = await sites.visit(sites.at("five.example.com", "/batch"), saysNo, { holds: holds() });
  await use("click", "Remove");
  await settle(BOTS);
  await presses(tab, 80);
  await settle(2_500);
  expect(sites.sent).toEqual([]);
  expect(asked).toHaveLength(3);
  await close();
});

test("a space or Enter typed into a text is no press", async () => {
  test.setTimeout(60_000);
  const { asked, holds } = overTheWindow(() => "no");
  const { tab, use, close } = await sites.visit(sites.at("six.example.com", "/batch"), saysNo, { holds: holds() });
  await use("click", "Ask to delete");
  await presses(tab, 320); // into the field
  await settle(5_500); // that was a press
  for (const key of ["a", " ", "Enter"]) await strikes(tab, key);
  await settle(1_500);
  expect([asked, sites.sent]).toEqual([[], []]);
  await close();
});

test("“Stop asking on this site” sends nothing, and from then on their clicks go", async () => {
  test.setTimeout(60_000);
  const { asked, holds } = overTheWindow(() => "stop");
  const { tab, use, close } = await sites.visit(sites.at("seven.example.com", "/batch"), saysNo, { holds: holds() });
  await use("click", "Remove");
  await settle(BOTS);
  await presses(tab, 80);
  await settle(1_800);
  expect(sites.sent).toEqual([]);
  await presses(tab, 80);
  await expect.poll(() => sites.sent).toEqual(['POST /batch ["remove-7","save-note"]']);
  expect(asked).toHaveLength(1);
  await close();
});

test("one question at a time; it ends when the tab closes, and then nothing is sent", async () => {
  test.setTimeout(60_000);
  let isGone = false;
  const asked: Again[] = [];
  const holds = new Holds(sites.chrome, null, (question, gone) => new Promise((resolve) => (asked.push(question), gone.addEventListener("abort", () => (isGone = true, resolve("send"))))));
  const { tab, use, close } = await sites.visit(sites.at("eight.example.com", "/batch"), saysNo, { holds });
  await use("click", "Remove");
  await settle(BOTS);
  for (const top of [80, 20, 200]) await presses(tab, top), await settle(900);
  expect(asked).toHaveLength(1);
  await close();
  await expect.poll(() => isGone).toBe(true);
  await settle();
  expect(sites.sent).toEqual([]);
});

test("where nobody sees a window, it waits for the bot's next step and comes as a card that says so", async () => {
  test.setTimeout(60_000);
  let isYes = false;
  const { tab, call, use, questions, card, close } = await sites.visit(sites.at("nine.example.com", "/tries"), ({ kind }) => kind !== "send" || isYes);
  await use("click", "Remove the invoice");
  await settle(BOTS);
  for (const top of [140, 140]) await presses(tab, top);
  await settle();
  expect(sites.sent).toEqual([]);
  isYes = true;
  tab.begins("their next message");
  await call("read");
  expect(questions().at(-1)).toMatchObject({ kind: "send", refused_before: "this" });
  expect(card()).toEqual(["POST /remove", `id: ${INVOICE}`]); // the last of the two
  expect(sites.sent).toHaveLength(1);
  await close();
});

test("while a no is open no rule covers what the bot's press sends, also on a server that doesn't know why", async () => {
  const { use, questions, close } = await sites.visit(sites.at("ten.example.com", "/retries"), saysNo);
  await use("click", "Edit the cart");
  await use("click", "Order");
  await use("click", "Order");
  const [first, second] = questions().map(({ sends, refused_before }) => ({ through: sends![0].through, refused_before }));
  expect([first.refused_before, second]).toEqual([undefined, { through: null, refused_before: "this" }]);
  await close();
});

test("a card waits, and the person clicks something else: the page's own second try doesn't take that for a yes", async () => {
  test.setTimeout(60_000);
  const { asked, holds } = overTheWindow(() => "no");
  let isPressed = false;
  const { use, close } = await sites.visit(sites.at("eleven.example.com", "/retries"), async ({ kind }, tab) => {
    if (kind !== "send" || isPressed) return true;
    isPressed = true;
    await settle(BOTS);
    await presses(tab, 80); // "Edit the cart"
    await settle(2_800);
    return true;
  }, { holds: holds() });
  expect((await use("click", "Order")).text).toContain("you sent nothing");
  expect(sites.sent).toEqual([]);
  expect(asked.map(({ before }) => before)).toEqual(["open"]);
  await close();
});

test("a no to something that's only read lasts, too: not by the page itself, nor through a click on something else", async () => {
  test.setTimeout(60_000);
  const { asked, holds } = overTheWindow(() => "no");
  const { tab, use, card, close } = await sites.visit(sites.at("twelve.example.com", "/plan"), saysNo, { holds: holds() });
  await use("click", "Cancel my plan");
  expect(card()).toEqual(["GET /api/plan", "set: free", "_: 1"]);
  await settle(4_500); // it tries again
  expect(sites.sent).toEqual([]);
  await presses(tab, 80);
  await settle(1_800);
  expect(sites.sent).toEqual([]);
  expect(asked.map(({ before }) => before)).toEqual(["this"]);
  await close();
});
