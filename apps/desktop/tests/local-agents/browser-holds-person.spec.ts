import { expect, test } from "@playwright/test";
import { coloursOf, program, settle, Sites } from "./browser-site";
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

/** The colour at a place of the card's picture, in the page's own measure. */
async function looksLike(tab: Awaited<ReturnType<Sites["visit"]>>["tab"], { picture }: BrowseAsk) {
  const wide = Number(await tab.look("innerWidth"));
  const { width, height, at } = coloursOf(picture!);
  expect(height).toBeGreaterThan(300);
  return (x: number, y: number) => at(Math.round((x * width) / wide), Math.round((y * width) / wide));
}
