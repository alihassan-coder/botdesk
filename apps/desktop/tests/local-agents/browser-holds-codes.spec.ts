import { expect, test } from "@playwright/test";
import { coloursOf, program, settle, Sites } from "./browser-site";
import type { Tab } from "../../src/local-agents/browser/window";

/*
 * Codes the person typed in the bot's window (ADR 0064): in pieces, short, or packed into something else by the page.
 * Nobody else sees them: not the model, not a card, not a picture. With a real Chrome.
 */

const box = (at: number, more = 'maxlength="1"') => `<input class="box" aria-label="Digit ${at + 1}" ${more} style="position:absolute;left:${20 + at * 50}px;top:20px;width:40px;height:40px">`;
const boxes = (more?: string) => Array.from({ length: 6 }, (_, at) => box(at, more)).join("");
const says = `<p id="said" style="position:absolute;left:20px;top:200px"></p>`;
const sites = new Sites({
  // The cursor goes on to the next box by itself, and the page says it all back.
  "/boxes": `<title>Boxes</title>${boxes()}${says}<script>const all=[...document.querySelectorAll('.box')];all.forEach((each,at)=>each.addEventListener('input',()=>{all[at+1]?.focus();const code=all.map(({value})=>value).join('');said.textContent='Your code is '+code+', so '+[...code].join(' ')}))</script>`,
  "/loose": `<title>Loose</title>${boxes("")}${says}<script>const all=[...document.querySelectorAll('.box')];all.forEach((each,at)=>each.addEventListener('input',()=>{all[at+1]?.focus();said.textContent='Your code is '+all.map(({value})=>value).join('')}))</script>`,
  "/pin": `<title>Pin</title><input id="pin" aria-label="Number" inputmode="numeric" maxlength="4" style="position:absolute;left:20px;top:20px;width:200px;height:40px"><button type="button" style="position:absolute;left:20px;top:80px" onclick="fetch('/pin',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({p:btoa(pin.value),q:btoa(JSON.stringify({user:'ada',pin:pin.value})),amount:'4711.50'})}).catch(()=>0)">Go on</button>${says}
    <script>pin.addEventListener('input',()=>said.textContent='PIN '+pin.value+' packed '+btoa(pin.value))</script>`,
  // Nothing says that it's a code but its name, and the page takes it apart.
  "/apart": `<title>Apart</title><label style="position:absolute;left:20px;top:20px">Your PIN<br><input id="pin" style="width:200px;height:40px"></label><button type="button" style="position:absolute;left:20px;top:120px" onclick="const all=[...pin.value];fetch('/apart',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({list:all,spaced:all.join(' . '),hex:all.map((each)=>each.charCodeAt().toString(16)).join(''),amount:'4711.50'})}).catch(()=>0)">Go on</button>`,
  "/amount": `<title>Amount</title><input id="many" aria-label="Quantity" inputmode="numeric" maxlength="3" style="position:absolute;left:20px;top:20px;width:200px;height:40px"><button type="button" style="position:absolute;left:20px;top:80px" onclick="fetch('/buy',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({quantity:many.value})}).catch(()=>0)">Go on</button>`,
});
test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.afterAll(() => sites.stop());

/** The person clicks into the field on the left and types, a key at a time. */
async function types(tab: Tab, text: string, y = 40): Promise<void> {
  for (const type of ["mousePressed", "mouseReleased"]) await tab["send"]("Input.dispatchMouseEvent", { type, x: 40, y, button: "left", clickCount: 1 });
  for (const key of text) {
    await tab["send"]("Input.dispatchKeyEvent", { type: "keyDown", key, text: key });
    await tab["send"]("Input.dispatchKeyEvent", { type: "keyUp", key });
  }
  await settle(300);
}
const COVERED = "[typed by the person]";

for (const [path, which] of [["/boxes", "that take one character"], ["/loose", "that only look like it"]] as const)
  test(`a code typed into six boxes ${which} is one code`, async () => {
    const { tab, call, close } = await sites.visit(sites.at("code.example.com", path));
    await types(tab, "839204");
    expect(await tab.look("said.textContent")).toContain("839204"); // the page has it all
    tab.begins("their next message");
    const { text } = await call("read");
    expect(text).toContain(`Your code is ${COVERED}`);
    expect(text.replace(/\s/g, "")).not.toContain("839204");
    await close();
  });

test("a PIN of four digits is covered in the page's words, on the card and in the picture, also as base64", async () => {
  const { tab, call, use, card, asked, close } = await sites.visit(sites.at("pin.example.com", "/pin"), ({ kind }) => kind !== "send");
  await types(tab, "4711");
  tab.begins("their next message");
  expect((await call("read")).text).toContain(`PIN ${COVERED} packed ${COVERED}`);
  await use("click", "Go on");
  expect(card()).toEqual(["POST /pin", "amount: 4711.50", "p: [covered]", "q: [covered]"]);
  expect(JSON.stringify(asked.map(({ picture: _, ...rest }) => rest))).not.toMatch(/"4711"|NDcxMQ|eyJ/);
  const { width, at } = coloursOf(asked.at(-1)!.picture!);
  const wide = Number(await tab.look("innerWidth"));
  expect(at(Math.round((40 * width) / wide), Math.round((40 * width) / wide))).toEqual([58, 58, 70]);
  await close();
});

test("a PIN in a field that only says so by its name is covered, also a digit at a time", async () => {
  const { tab, use, card, asked, close } = await sites.visit(sites.at("apart.example.com", "/apart"), ({ kind }) => kind !== "send");
  await types(tab, "4711", 60);
  tab.begins("their next message");
  await use("click", "Go on");
  expect(card()).toEqual(["POST /apart", "amount: 4711.50", ...[1, 2, 3, 4].map((at) => `list ${at}: (private)`), "spaced: [covered]", "hex: [covered]"]);
  expect(JSON.stringify(asked.map(({ picture: _, ...rest }) => rest))).not.toMatch(/"4711"|4 \. 7|3437/);
  await close();
});

test("how many of something they typed is still on the card", async () => {
  const { tab, use, card, close } = await sites.visit(sites.at("many.example.com", "/amount"), ({ kind }) => kind !== "send");
  await types(tab, "150");
  tab.begins("their next message");
  await use("click", "Go on");
  expect(card()).toEqual(["POST /buy", "quantity: 150"]);
  await close();
});
