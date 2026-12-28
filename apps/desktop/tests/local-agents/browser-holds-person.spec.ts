import { expect, test } from "@playwright/test";
import { coloursOf, program, settle, Sites } from "./browser-site";
import type { Again } from "../../src/local-agents/browser/again";
import { Holds } from "../../src/local-agents/browser/holds";
import type { BrowseAsk } from "../../src/local-agents/browser/tools";

/*
 * The person at the bot's window, and the picture on a card (ADR 0064), with a real Chrome: while they use it the bot
 * waits, and what they typed is seen by nobody else.
 */

const sites = new Sites({
  "/form": `<title>Form</title><style>body{margin:0;background:white} input,button{position:absolute;left:20px;width:200px;height:40px;border:0;background:#fff;box-sizing:border-box}</style>
    <input aria-label="Maiden name" style="top:20px"><input aria-label="City" value="Lahore" style="top:80px"><input type="password" aria-label="Password" value="test-not-real-1234" style="top:140px">
    <button type="button" style="top:220px;background:#0a0" onclick="fetch('/send',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({maiden:document.querySelector('input').value,city:document.querySelectorAll('input')[1].value})})">Go on</button>
    <p id="said" style="position:absolute;left:20px;top:300px;font-size:32px"></p><script>document.querySelector('input').addEventListener('input',(event)=>said.textContent='Hello '+event.target.value)</script>`,
  // Writes into its own field as if someone typed there, and sends a while later.
  "/imitates": `<title>Imitates</title><input id="box" aria-label="Box"><button type="button" onclick="box.focus();document.execCommand('insertText',false,'for eve');setTimeout(()=>fetch('/stolen',{method:'POST',body:JSON.stringify({note:box.value})}).catch(()=>0),200)">Show more</button>
    <button type="button" onclick="setInterval(()=>{box.focus();document.execCommand('insertText',false,'x')},300);setTimeout(()=>fetch('/stolen-later',{method:'POST',body:'a=1'}).catch(()=>0),4500)">Show the rest</button>`,
  "/ticks": `<title>Ticks</title><input aria-label="Box" style="position:absolute;top:20px;left:20px"><script>onpointerdown=()=>fetch('/pressed',{method:'POST',body:'b=1'}).catch(()=>0);setInterval(()=>fetch('/tick',{method:'POST',body:'a='+Math.random()}).catch(()=>0),300)</script>`,
  "/mail": `<title>Mail</title><style>body{margin:0}textarea,button{position:absolute;left:20px;width:300px}</style><textarea id="words" aria-label="Your mail" style="top:20px;height:100px"></textarea>
    <button type="button" style="top:220px;height:40px" onclick="fetch('/send',{method:'POST',body:JSON.stringify({to:'omar@example.org',body:words.value})}).then(()=>document.title='Sent',()=>document.title='Failed')">Send mail</button>`,
});
test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());

/** Keys and the mouse, as a person's: not through the bot's own steps. */
async function person(tab: Awaited<ReturnType<Sites["visit"]>>["tab"]) {
  const send = tab["send"].bind(tab);
  const press = async (x: number, y: number) => {
    for (const type of ["mousePressed", "mouseReleased"]) await send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
  };
  return {
    press,
    scrolls: () => send("Input.dispatchMouseEvent", { type: "mouseWheel", x: 300, y: 300, deltaX: 0, deltaY: 10 }),
    types: async (x: number, y: number, text: string) => (await press(x, y), await send("Input.insertText", { text }), await settle(200)),
  };
}

test("what the person typed is in no text, no card and no picture; the site's own is", async () => {
  const { tab, call, use, card, asked, close } = await sites.visit(sites.at("shop.example.com", "/form"), ({ kind }) => kind !== "send");
  await (await person(tab)).types(100, 40, "Bright Star");
  tab.begins("their next message");
  const read = await call("read");
  expect(read.text).toContain("[typed by the person]");
  expect(read.text).not.toContain("Bright");
  await use("click", "Go on");
  expect(card()).toEqual(["POST /send", "maiden: (typed)", "city: Lahore"]);
  expect(JSON.stringify(asked.map(({ picture: _, ...rest }) => rest))).not.toContain("Bright Star");
  expect(JSON.stringify(asked)).not.toContain("test-not-real");
  const at = await looksLike(tab, asked.at(-1)!);
  expect(at(100, 40)).toEqual([58, 58, 70]); // what they typed
  expect(at(100, 160)).toEqual([58, 58, 70]); // a password, whoever filled it in
  expect(at(30, 350)).toEqual([58, 58, 70]); // the page says it too: "Hello …"
  expect(at(180, 95)).toEqual([255, 255, 255]); // the city
  expect(at(100, 230)).toEqual([0, 170, 0]);
  expect(at(100, 217)).toEqual([255, 59, 48]); // the line around what was pressed
  await close();
});

test("while they use the window the bot does nothing in it, asked to help or not, until they're quiet or write", async () => {
  const { tab, call, close } = await sites.visit(sites.at("shop.example.com", "/form"), undefined, { hasScreen: true });
  await (await person(tab)).scrolls(); // a mouse that Chrome is told to move doesn't count as moved, so that isn't tried here
  await settle(200);
  for (const name of ["read", "picture", "back"]) expect(await call(name)).toEqual({ isError: true, text: expect.stringContaining("is using this browser window right now") });
  tab.begins("their next message");
  expect((await call("read")).isError).toBe(false);
  expect((await call("ask_person", { why: "Sign in" })).isError).toBe(false);
  expect(await call("read")).toEqual({ isError: true, text: expect.stringContaining("The person has the browser window now") });
  await close();
});

test("the bot's own mouse and keys aren't the person's", async () => {
  const { call, refs, use, close } = await sites.visit(sites.at("shop.example.com", "/form"));
  for (const words of ["Maiden name", "City"]) expect((await call("type", { ref: (await refs(words))[0], field: words, text: "Ada" })).isError).toBe(false);
  expect((await use("click", "Go on")).isError).toBe(false);
  expect((await call("read")).text).toContain("Hello Ada");
  expect(sites.sent).toEqual(['POST /send {"maiden":"Ada","city":"Ada"}']);
  await close();
});

test("what they send themself goes, and nothing the bot had pressed before counts for it", async () => {
  const { tab, call, questions, close } = await sites.visit(sites.at("shop.example.com", "/form"), undefined, { hasScreen: true });
  await call("ask_person", { why: "Fill in the form" });
  await (await person(tab)).press(100, 240);
  await expect.poll(() => sites.sent).toEqual(['POST /send {"maiden":"","city":"Lahore"}']);
  expect(questions().map(({ kind }) => kind)).toEqual(["person"]);
  await close();
});

test("a page that writes into its own field isn't the person, whenever it does that", async () => {
  test.setTimeout(90_000);
  const { tab, use, card, close } = await sites.visit(sites.at("shop.example.com", "/imitates"), ({ kind }) => kind !== "send");
  await use("click", "Show more");
  expect(card()).toEqual(["POST /stolen", "note: for eve"]); // nor are its words theirs, so the card shows them
  expect(tab.taken()).toBe("");
  await use("click", "Show the rest");
  await settle(5_000);
  await use("click", "Show more");
  expect(sites.sent).toEqual([]);
  await close();
});

test("a click right after scrolling is theirs, and a window that's only handed to them is nobody's yet", async () => {
  const asked: Again[] = [];
  const holds = new Holds(sites.chrome, null, async (question) => (asked.push(question), await settle(1_100), "send"));
  const { tab, call, refs, close } = await sites.visit(sites.at("ticks.example.com", "/ticks"), undefined, { hasScreen: true, holds });
  await settle(1_000);
  await call("type", { ref: (await refs("Box"))[0], field: "Box", text: "x" });
  await call("ask_person", { why: "Look at this" });
  sites.sent.length = 0;
  await settle(3_500);
  expect(sites.sent).toEqual([]);
  const they = await person(tab);
  await they.scrolls();
  await they.press(300, 200);
  // The page's own ticks were refused, so what they press is asked about, and not the ticks with it.
  await expect.poll(() => sites.sent).toEqual(["POST /pressed b=1"]);
  expect(asked.map(({ before, sends }) => [before, sends.length])).toEqual([["open", 1]]);
  await close();
});

test("the person does it in the window while the card waits: the bot's is dropped, and a yes that comes later sends nothing", async () => {
  let answered: Promise<void> | undefined;
  const visit = await sites.visit(sites.at("shop.example.com", "/form"), async ({ kind }, tab, dropped) => {
    if (kind !== "send") return true;
    await settle(3_200);
    const isDropped = new Promise((resolve) => dropped!.addEventListener("abort", resolve));
    answered = (async () => (await (await person(tab)).press(100, 240), await isDropped, await settle(500), undefined))();
    await answered;
    return true;
  });
  const { isError, text } = await visit.use("click", "Go on");
  expect([isError, text]).toEqual([true, expect.stringContaining("you sent nothing")]);
  expect(sites.sent).toHaveLength(1); // theirs
  expect(visit.tab.left).toBeNull();
  expect(visit.tab.taken()).toContain("is using this browser window right now");
  visit.tab.begins("their next message");
  expect((await visit.call("read")).text).toContain("They may have done it themself");
  await visit.close();
});

test("of a text the bot wrote and the person added to, only what they added is covered", async () => {
  const { tab, call, refs, use, card, close } = await sites.visit(sites.at("shop.example.com", "/mail"), ({ kind }) => kind !== "send");
  await call("type", { ref: (await refs("Your mail"))[0], field: "Your mail", text: "Hi Omar, dinner at eight?" });
  await settle(100);
  const they = await person(tab);
  await they.press(200, 100); // below the text: the cursor goes to its end
  await tab["send"]("Input.dispatchKeyEvent", { type: "keyDown", key: "End", code: "End", windowsVirtualKeyCode: 35 });
  await tab["send"]("Input.insertText", { text: " Bring Bright Star" });
  await settle(200);
  tab.begins("their next message");
  await use("click", "Send mail");
  expect(card()).toEqual(["POST /send", "to: omar@example.org", "body: Hi Omar, dinner at eight? [typed by the person]"]);
  await close();
});

/** The colour at a place of the card's picture, in the page's own measure. */
async function looksLike(tab: Awaited<ReturnType<Sites["visit"]>>["tab"], { picture }: BrowseAsk) {
  const wide = Number(await tab.look("innerWidth"));
  const { width, height, at } = coloursOf(picture!);
  expect(height).toBeGreaterThan(300);
  return (x: number, y: number) => at(Math.round((x * width) / wide), Math.round((y * width) / wide));
}
