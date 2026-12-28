import { test } from "@playwright/test";
import { program, settle, Sites } from "./browser-site";
import type { Again, Answer } from "../../src/local-agents/browser/again";
import { Holds } from "../../src/local-agents/browser/holds";
import type { Tab } from "../../src/local-agents/browser/window";

/*
 * How often ordinary sites ask (ADR 0064), with a real Chrome: a document that saves by itself, a chat, and a shop. First
 * the bot works there and gets a yes to all it wants to send. Then the person does the same in that window: when nothing is
 * open on the site, and when they had said no to something there.
 */

const button = (words: string, does: string, at: number) => `<button type="button" style="position:absolute;left:20px;top:${at}px;width:200px;height:40px" onclick="${does}">${words}</button>`;
const field = (name: string) => `<textarea aria-label="${name}" style="position:absolute;left:20px;top:60px;width:300px;height:60px"></textarea>`;
const script = (does: string) => `<script>const its=document.querySelector('textarea');const post=(path,what)=>fetch(path,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(what)}).then(()=>true,()=>false);${does}</script>`;
const sites = new Sites({
  // Saves half a second after the last letter, with a number that goes up, and says all the time who's there.
  "/doc": `<title>Doc</title>${field("Text")}${button("Share", "post('/share',{doc:4,to:'the team'})", 200)}${button("Bold", "document.title='Bold'", 260)}${button("Delete", "post('/delete',{doc:4})", 320)}
    ${script("let version=7,soon;its.oninput=()=>{clearTimeout(soon);soon=setTimeout(()=>post('/autosave',{doc:4,text:its.value,version:++version}),500)};setInterval(()=>post('/here',{doc:4,at:Date.now()}),400)")}`,
  // Tells that someone is writing, asks for new messages with where it was last, and marks as read.
  "/chat": `<title>Chat</title>${field("Message")}${button("Send", "says()", 200)}${button("Next room", "room++;document.title='Room '+room;post('/read',{room})", 260)}${button("Leave", "post('/leave',{room})", 320)}
    ${script("let room=4,seen=100;const says=()=>{const text=its.value.trim();its.value='';return text&&post('/message',{room,text})};its.oninput=()=>post('/typing',{room});its.onkeydown=(event)=>{if(event.key==='Enter'){event.preventDefault();says()}};setInterval(()=>post('/poll',{room,since:++seen}),400);post('/read',{room})")}`,
  // Counts what's looked at, and puts together what else one may like, each time a page is opened.
  "/shoes": `<title>Shoes</title><a href="/basket" style="position:absolute;top:20px">Basket</a>${button("Size 42", "document.title='Shoes 42'", 200)}${button("Add to basket", "post('/basket/add',{item:'shoes',size:42,quantity:1}).then(()=>document.title='Added')", 260)}${button("Report this", "post('/report',{item:'shoes'})", 320)}
    ${script("post('/viewed',{item:'shoes'});post('/recommended',{item:'shoes',count:8})")}`,
  "/basket": `<title>Basket</title><p>Shoes 42</p>${button("Two pairs", "post('/basket/change',{item:'shoes',quantity:2}).then(()=>document.title='Two')", 200)}${button("Place order", "post('/order',{total:'102.50'}).then(()=>document.title='Ordered')", 260)}
    ${script("post('/recommended',{item:'basket',count:8})")}`,
});

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());

/** The person presses the button at this height. */
const presses = async (tab: Tab, y: number) => {
  for (const type of ["mousePressed", "mouseReleased"]) await tab["send"]("Input.dispatchMouseEvent", { type, x: 100, y: y + 20, button: "left", clickCount: 1 });
  await settle(2_500);
};
/** They write this into the field, and end with Enter when the page sends for that. */
const writes = async (tab: Tab, text: string, enter = false) => {
  for (const type of ["mousePressed", "mouseReleased"]) await tab["send"]("Input.dispatchMouseEvent", { type, x: 100, y: 80, button: "left", clickCount: 1 });
  for (const letter of text) for (const type of ["keyDown", "keyUp"]) await tab["send"]("Input.dispatchKeyEvent", { type, key: letter, ...(type === "keyDown" ? { text: letter } : {}) });
  if (enter) for (const type of ["keyDown", "keyUp"]) await tab["send"]("Input.dispatchKeyEvent", { type, key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, ...(type === "keyDown" ? { text: "\r" } : {}) });
  await settle(2_500);
};

type Visit = Awaited<ReturnType<Sites["visit"]>>;
interface Site {
  path: string;
  /** What the bot does; what the person does after it. */
  bot: (visit: Visit) => Promise<void>;
  person: (tab: Tab) => Promise<void>;
  /** The button the person says no to. */
  no: string;
}
const pages: Record<string, Site> = {
  doc: {
    path: "/doc",
    bot: async ({ use }) => {
      await use("type", "Text", { text: "Hello" });
      await use("click", "Bold");
      await use("click", "Share");
    },
    person: async (tab) => {
      await writes(tab, "one");
      await presses(tab, 260);
      await writes(tab, "two");
      await presses(tab, 200);
    },
    no: "Delete",
  },
  chat: {
    path: "/chat",
    bot: async ({ use }) => {
      for (const text of ["Hello", "I'll be there"]) {
        await use("type", "Message", { text });
        await use("click", "Send");
      }
    },
    person: async (tab) => {
      await writes(tab, "one", true);
      await writes(tab, "two");
      await presses(tab, 200);
      await presses(tab, 260);
    },
    no: "Leave",
  },
  shop: {
    path: "/shoes",
    bot: async ({ use }) => {
      await use("click", "Size 42");
      await use("click", "Add to basket");
      await use("follow", "Basket");
      await use("click", "Two pairs");
      await use("click", "Place order");
    },
    person: async (tab) => {
      await presses(tab, 200);
      await presses(tab, 260);
    },
    no: "Report this",
  },
};

for (const [name, { path, bot, person, no }] of Object.entries(pages))
  test(`how often it asks: ${name}`, async () => {
    test.setTimeout(120_000);
    const counted: Record<string, unknown> = {};
    for (const after of ["nothing", "a no"]) {
      const asked: Again[] = [];
      const holds = new Holds(sites.chrome, null, async (question): Promise<Answer> => (asked.push(question), await settle(1_100), "send"));
      let isNo = false;
      const visit = await sites.visit(sites.at(`${name}-${after.replace(" ", "-")}.example.${after === "nothing" ? "com" : "org"}`, path), ({ kind }) => !isNo || kind !== "send", { holds });
      await settle(2_000);
      if (after === "nothing") {
        await bot(visit);
        counted.bot = visit.questions().map(({ kind, sends }) => [kind, ...(sends ?? []).map(({ address }) => new URL(address).pathname)].join(" "));
        counted.bots = [...new Set(sites.sent.map((each) => each.split(" ")[1]))];
      } else {
        isNo = true;
        await visit.use("click", no);
      }
      await settle(3_200);
      const [before, open] = [sites.sent.length, holds.matters.sites.length > 0];
      if (name === "shop" && after === "nothing") await visit.call("open", { url: sites.at("shop-nothing.example.com", "/shoes") });
      await person(visit.tab);
      counted[`person after ${after}`] = { open, asked: asked.map(({ before: why, sends }) => [why, ...sends.map(({ address }) => new URL(address).pathname)].join(" ")), went: sites.sent.slice(before).map((each) => each.replace(/"at":\d+/, '"at":0')).filter((each, index, all) => all.indexOf(each) === index) };
      await visit.close();
    }
    console.log(name, JSON.stringify(counted, null, 1));
  });
