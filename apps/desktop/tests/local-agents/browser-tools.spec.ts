import { expect, test } from "@playwright/test";
import type { Found, PageElement, PageView, Place } from "../../src/local-agents/browser/page";
import { browse, BrowserProblem, type BrowseAsk, type BrowserDriver, type Reach } from "../../src/local-agents/browser/tools";
import { soundsFinal } from "../../src/local-agents/browser/words";

/* What the bots' browser does and asks (ADR 0058), with a pretend window. */

const SHOP = "https://shop.example.com/cart";
/** A form as the page describes it: how it's sent ("": the page doesn't say), where to, and by which button. */
const form = (method: string, more: Partial<NonNullable<PageElement["form"]>> = {}): PageElement["form"] => ({ method, to: SHOP, button: "", ...more });
const el = (ref: number, tag: string, name: string, more: Partial<PageElement> = {}): PageElement => ({ ref, tag, name, words: name, type: "", role: "", href: "", form: null, submits: false, searches: false, autocomplete: "", editable: false, ...more });

class PretendWindow implements BrowserDriver {
  url: string | null = SHOP;
  elements: PageElement[] = [
    el(1, "a", "Shoes", { href: "https://shop.example.com/shoes" }),
    el(2, "input", "Search the shop", { type: "search", searches: true, form: form("") }),
    el(3, "button", "Add to cart", { type: "button" }),
    el(4, "button", "Place order", { type: "button" }),
    el(5, "input", "Delivery note", { type: "text" }),
    el(6, "input", "Password", { type: "password" }),
    el(7, "input", "Number", { type: "text", autocomplete: "cc-number" }),
    el(8, "select", "Size"),
    el(9, "button", ""),
    el(10, "button", "Go on", { type: "submit", submits: true, form: form("post") }),
    el(11, "textarea", "Write a message"),
  ];
  blocked: Found["blocked"] = "";
  paying = false;
  did: string[] = [];
  reach: Reach | null = null;
  /** The document that's open: a new one with every page. */
  document = "1";
  place = (): Place | null => (this.url ? { document: this.document, address: this.url } : null);
  keepTo = (reach: Reach) => void (this.reach = reach);
  async view(): Promise<PageView> {
    return { url: this.url!, title: "Shop", text: "Your cart", elements: this.elements };
  }
  async open(url: string) {
    this.did.push(`open ${url}`);
    this.url = url;
    return this.view();
  }
  async follow(url: string) {
    this.did.push(`follow ${url}`);
    this.url = url;
    return this.view();
  }
  async look(script: string) {
    const element = this.elements.find((each) => script.includes(`numbered("${each.ref}")`));
    return element ? { element, x: element.ref * 10, y: 5, blocked: this.blocked, paying: this.paying } : null;
  }
  async click({ element }: Found, yes: boolean) {
    this.did.push(`click ${element.ref}${yes ? " (yes)" : ""}`);
  }
  async type({ element }: Found, text: string, enter: boolean, yes: boolean) {
    this.did.push(`type ${element.ref} ${text}${enter ? " ⏎" : ""}${yes ? " (yes)" : ""}`);
  }
  async pick({ element }: Found, option: string, yes: boolean) {
    if (option !== "42") return ["41", "42"];
    this.did.push(`pick ${element.ref} ${option}${yes ? " (yes)" : ""}`);
    return null;
  }
  async back() {
    this.did.push("back");
  }
  settled = () => this.view();
  picture = async () => "browser/page.png";
  async show() {
    this.did.push("show");
  }
}

function setUp(answer: (ask: BrowseAsk) => boolean | Promise<boolean> = () => true) {
  const window = new PretendWindow();
  const asked: BrowseAsk[] = [];
  const call = (name: string, args: Record<string, unknown> = {}) =>
    browse(window, async (ask) => (asked.push(ask), { allowed: await answer(ask) }), `browser__${name}`, args);
  return { window, asked, call };
}

test("it reads a page as text and numbers, and says what each number is", async () => {
  const { call, asked } = setUp();
  const { text, isError } = await call("open", { url: SHOP });
  expect(isError).toBe(false);
  expect(text).toContain("Your cart");
  expect(text).toContain('[1] link "Shoes" → https://shop.example.com/shoes');
  expect(text).toContain('[2] search box "Search the shop"');
  expect(text).toContain('[6] private field "Password"');
  expect(asked).toEqual([{ kind: "open", site: "shop.example.com", title: "Open shop.example.com", address: SHOP }]);
});

test("what it does is asked as what it is", async () => {
  const { window, asked, call } = setUp();
  await call("follow", { ref: 1 });
  window.url = SHOP;
  await call("search", { ref: 2, text: "boots" });
  await call("click", { ref: 3, what: 'the "Add to cart" button' });
  await call("choose", { ref: 8, field: "Size", option: "42" });
  await call("type", { ref: 5, field: "Delivery note", text: "Ring twice" });
  await call("click", { ref: 4, what: "Place order" }); // by its words
  await call("click", { ref: 10, what: "Go on" }); // it sends a form
  await call("click", { ref: 3, what: "Add to cart", final: true }); // the agent says so itself
  await call("type", { ref: 11, field: "Write a message", text: "Hi", enter: true }); // Enter sends
  expect(asked.map((ask) => ask.kind)).toEqual(["read", "search", "use", "use", "use", "final", "final", "final", "final"]);
  expect(asked[4]).toMatchObject({ title: 'Type into "Delivery note"', text: "Ring twice" }); // a person sees the words
  expect(window.did).toEqual(["follow https://shop.example.com/shoes", "type 2 boots ⏎", "click 3", "pick 8 42", "type 5 Ring twice", "click 4 (yes)", "click 10 (yes)", "click 3 (yes)", "type 11 Hi ⏎ (yes)"]);
});

test("only what the page says is a search is one; any other form that's sent is final, also one that doesn't say how", async () => {
  const kinds: [PageElement, "search" | "use" | "final"][] = [
    [el(1, "input", "Search", { type: "search", searches: true }), "search"], // outside a form
    [el(1, "input", "Search", { type: "text", searches: true, form: form("") }), "search"], // in role=search
    [el(1, "input", "Find", { type: "text", form: form("get") }), "search"], // sent as an address, and it says so
    [el(1, "input", "Amount", { type: "text", form: form("") }), "final"], // as in most React apps
    [el(1, "input", "Search", { type: "search", searches: true, form: form("post") }), "final"],
    [el(1, "input", "Amount", { type: "text", form: form("get", { button: "Pay" }) }), "final"],
    [el(1, "button", "Continue", { submits: true, form: form("") }), "final"],
    [el(1, "button", "Go", { submits: true, form: form("get") }), "use"],
    [el(1, "button", "Go", { submits: true, searches: true, form: form("") }), "use"],
    [el(1, "button", "More options", { type: "button", form: form("") }), "use"], // doesn't send it
    [el(1, "button", "Close", { words: "Close Delete account" }), "final"], // called something else than it reads
  ];
  for (const [element, kind] of kinds) {
    const { window, asked, call } = setUp();
    window.elements = [element];
    const box = element.tag === "input";
    const { isError } = await call(box ? "type" : "click", { ref: 1, [box ? "field" : "what"]: element.name, ...(box ? { text: "40", enter: true } : {}) });
    expect([asked.map((ask) => ask.kind), isError], JSON.stringify(element)).toEqual([[kind], false]);
    expect(window.did[0].endsWith("(yes)"), JSON.stringify(element)).toBe(kind === "final"); // what the page asks after it
  }
});

test("passwords, cards and codes are the person's to type, whoever would allow it", async () => {
  const { window, asked, call } = setUp();
  for (const [ref, field] of [[6, "Password"], [7, "Number"]] as const) {
    expect(await call("type", { ref, field, text: "x" })).toMatchObject({ isError: true, text: expect.stringContaining("for the person to fill in") });
  }
  window.elements = [el(1, "input", "Enter the 6-digit verification code", { type: "text" })];
  expect((await call("type", { ref: 1, field: "Enter the 6-digit verification code", text: "123456" })).isError).toBe(true);
  expect([...asked, ...window.did]).toEqual([]);
});

test("on a page about paying, any button may be the one that pays", async () => {
  const { window, asked, call } = setUp();
  window.elements = [el(1, "button", "Fortsett", { type: "button" }), el(2, "input", "Gift", { type: "checkbox" })];
  window.paying = true;
  await call("click", { ref: 1, what: "Fortsett" });
  await call("click", { ref: 2, what: "Gift" });
  expect(asked.map((ask) => ask.kind)).toEqual(["final", "use"]);
});

test("the person is asked in the window, and the agent told to stop there", async () => {
  const { window, asked, call } = setUp();
  expect((await call("ask_person", { why: "Sign in to the shop" })).text).toContain("finish your reply");
  expect((await call("ask_person")).isError).toBe(true);
  expect([window.did, asked]).toEqual([["show"], []]);
});

test("a link is opened by its address, never clicked: a click on it could do anything", async () => {
  const { window, call } = setUp();
  await call("click", { ref: 1, what: "Shoes" });
  expect(window.did).toEqual(["follow https://shop.example.com/shoes"]);
});

test("a person's no is a no, and nothing happens", async () => {
  const { window, call } = setUp((ask) => ask.kind !== "final");
  expect(await call("click", { ref: 4, what: "Place order" })).toMatchObject({ isError: true });
  expect(window.did).toEqual([]);
});

test("nothing is done on a page that changed while a person decided", async () => {
  for (const change of [
    (window: PretendWindow) => (window.elements[3] = el(4, "button", "Delete account", { type: "button" })), // the number means something else now
    (window: PretendWindow) => (window.url = "https://evil.example.net/"),
    (window: PretendWindow) => (window.url = "https://shop.example.com/cart/2"), // another page of the same site that looks the same
    (window: PretendWindow) => (window.document = "2"), // loaded again
    (window: PretendWindow) => (window.elements[3] = el(4, "button", "Place order", { type: "submit", submits: true, form: form("post", { to: "https://evil.example.net/" }) })),
    (window: PretendWindow) => (window.elements = []),
  ]) {
    const world = setUp(() => (change(world.window), true));
    expect(await world.call("click", { ref: 4, what: "Place order" })).toMatchObject({ isError: true, text: expect.stringContaining("changed meanwhile") });
    expect(world.window.did).toEqual([]);
  }
});

test("the same button on a page that was drawn anew is still found, also when it's at another spot of the page", async () => {
  const world = setUp(() => {
    world.window.url = `${SHOP}#total`;
    world.window.elements = [el(1, "button", "Close", { type: "button" }), el(2, "button", "Place order", { type: "button" })];
    return true;
  });
  expect((await world.call("click", { ref: 4, what: "Place order" })).isError).toBe(false);
  expect(world.window.did).toEqual(["click 2 (yes)"]);
});

test("a card can't say something else than the button does", async () => {
  const { asked, call } = setUp();
  expect((await call("click", { ref: 4, what: "Add to cart" })).text).toContain('[4] reads "Place order"');
  expect((await call("click", { ref: 9, what: "the menu" })).text).toContain("has no words on it");
  expect(asked).toEqual([]);
});

test("mistakes are explained", async () => {
  const { window, call } = setUp();
  expect((await call("open", { url: "file:///C:/Users" })).text).toContain("isn't a web address");
  expect((await call("click", { ref: 99, what: "x" })).text).toContain("There's no [99]");
  expect((await call("choose", { ref: 8, field: "Size", option: "50" })).text).toBe('It has no option "50". It has: 41, 42.');
  for (const [blocked, why] of [["covered", "behind something else"], ["frame", "another page's window"], ["inner", "full of other buttons"]] as const) {
    window.blocked = blocked;
    expect((await call("click", { ref: 3, what: "Add to cart" })).text).toContain(why);
  }
  window.open = async () => Promise.reject(new BrowserProblem("The site didn't answer."));
  expect(await call("open", { url: SHOP })).toEqual({ text: "The site didn't answer.", isError: true });
  window.url = null;
  expect((await call("read")).text).toContain("No page is open");
  expect(window.did).toEqual([]);
});

test("words that can't be taken back are known in many languages", () => {
  for (const label of ["Pay now", "Place order", "SEND", "Delete account", "Check out", "Jetzt kaufen", "Löschen", "Enviar", "Supprimer", "Gönder", "发送", "購入する", "Оплатить", "إرسال", "بھیجیں"]) expect(soundsFinal(label), label).toBe(true);
  for (const label of ["Add to cart", "Next", "Show more", "Filter", "Close", "Sort by price", "Payment options"]) expect(soundsFinal(label), label).toBe(false);
});
