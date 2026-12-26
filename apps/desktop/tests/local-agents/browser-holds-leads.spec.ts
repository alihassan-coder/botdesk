import { expect, test } from "@playwright/test";
import { program, Sites } from "./browser-site";

/*
 * Which one it's about, and where a step leads (ADR 0058, 0064), with a real Chrome: the row on the card, an address that
 * does something by being opened, a form that's sent as an address, and what's said when something went wrong halfway.
 */

const post = (path: string) => `fetch('${path}',{method:'POST'})`;
const row = (number: number, who: string) => `<tr><td>Invoice ${number}</td><td>${who}</td><td><button type="button" onclick="fetch('/delete/'+this.closest('tr').cells[0].innerText.slice(8),{method:'POST'})">Delete</button></td></tr>`;
const sites: Sites = new Sites({
  "/invoices": `<title>Invoices</title><h1>Invoices</h1><table>${row(1041, "Omar Aziz")}${row(1042, "Sara Khan")}${row(1043, "Zoë Lang")}</table>`,
  // As apps draw lists that aren't tables, with what's in them only told apart by its text.
  "/cards": `<title>Cards</title><h2>Saved cards</h2><div class="list">${["Work", "Home"].map((name) => `<div><div><b>${name}</b> card</div><div><button type="button" onclick="${post(`/remove/${name}`)}">Remove</button></div></div>`).join("")}</div>`,
  // A mailbox: under the mouse a row shows its buttons in place of the time.
  "/hover": `<title>Mail</title><style>li:hover time{display:none} li button{position:absolute;left:300px;opacity:0.01} li:hover button{opacity:1}</style><ul><li>Sara Khan <time>10:24</time> <button type="button" title="Delete" onclick="${post("/delete/sara")}">Delete</button></li></ul>`,
  "/bank": `<title>Bank</title><form action="/transfer" method="get"><label>To <input name="to" value="Eve"></label><label>How much <input name="amount" value="100"></label><button>Go</button></form>`,
  "/dead": `<title>Order</title><form action="/hangs-up" method="post"><button>Place order</button></form>`,
  "/hangs-up": () => null,
  "/short": () => ({ redirect: sites.at("other.example.org", "/confirm?order=7") }),
  "/start": `<title>Start</title><form action="/short" method="get"><input type="search" name="q"><button>Go</button></form><button type="button" onclick="location = '/account/delete'">Go on</button><form action="/buy" method="post"><button>Place order</button></form>`,
  "/buy": () => ({ redirect: "/order/confirm" }),
  "/items": `<title>Items</title><p>Items</p>`,
});

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());
const shop = (path: string) => sites.at("shop.example.com", path);

test("the card says which row it's about, and that row's button is pressed", async () => {
  const { use, questions, first, close } = await sites.visit(shop("/invoices"));
  expect(first.text).toContain('button "Delete", in: Invoice 1042, Sara Khan'); // the bot can tell them apart too
  await use("click", "Delete", { at: 1 });
  expect(questions()).toMatchObject([{ kind: "send", title: 'Click the "Delete" button', where: "Invoice 1042, Sara Khan", sends: [{ address: shop("/delete/1042") }] }]);
  expect(sites.sent).toEqual(["POST /delete/1042"]);
  await close();
  const cards = await sites.visit(shop("/cards"));
  await cards.use("click", "Remove", { at: 1 });
  expect(cards.questions()[0].where).toBe("Home card");
  await cards.close();
  const hover = await sites.visit(shop("/hover"));
  expect(await hover.use("click", "Delete")).toMatchObject({ isError: false });
  expect(sites.sent.at(-1)).toBe("POST /delete/sara");
  await hover.close();
});

test("a form that's sent as an address waits like any other", async () => {
  const { use, card, close } = await sites.visit(shop("/bank"), ({ kind }) => kind !== "send");
  await use("click", "Go");
  expect(card()).toEqual(["GET /transfer", "to: Eve", "amount: 100"]);
  expect(sites.sent).toEqual([]);
  await close();
});

test("what was agreed to and then went wrong isn't said to have failed: it may have been done", async () => {
  const { use, close } = await sites.visit(shop("/dead"));
  const { isError, text } = await use("click", "Place order");
  expect([isError, new Set(sites.sent).size]).toEqual([true, 1]); // Chrome may knock twice
  expect(text).toContain("may have been done");
  expect(text).not.toMatch(/nothing was (?:done|sent)|try (?:once more|again)/i);
  await close();
});

test("an address, a search or a button that leads on to an address that does something: that one is asked by itself", async () => {
  const there = sites.at("other.example.org", "/confirm?order=7");
  // Somebody said yes to it, so it may lead to any site.
  const { call, use, first, questions, close } = await sites.visit(shop("/start"), ({ kind }) => ({ allowed: kind !== "send", elsewhere: true }));
  const searching = { ref: Number(first.text.match(/\[(\d+)\] search box/)![1]), text: "shoes" };
  expect((await call("search", searching)).isError).toBe(true);
  expect(questions().at(-1)).toMatchObject({ kind: "send", sends: [{ method: "GET", address: sites.at("other.example.org", "/confirm") }] });
  await call("open", { url: shop("/start") });
  expect((await call("open", { url: shop("/short") })).text).toContain("wasn't opened");
  expect(sites.sent).toEqual([]);
  expect((await call("open", { url: there })).isError).toBe(false);
  expect(questions().at(-1)).toMatchObject({ kind: "final", address: there });
  expect(sites.sent.splice(0)).toHaveLength(1);
  await call("open", { url: shop("/start") });
  expect((await use("click", "Go on")).isError).toBe(true);
  expect(sites.sent).toEqual([]);
  expect(questions().at(-1)).toMatchObject({ kind: "send", sends: [{ method: "GET", address: shop("/account/delete") }] });
  await close();
});

test("a final step may end at its own site's address for that, and going back to one is asked too", async () => {
  const { call, use, questions, close } = await sites.visit(shop("/start"));
  expect((await use("click", "Place order")).text).toContain("/order/confirm");
  expect(questions()).toHaveLength(1);
  await call("open", { url: shop("/items") });
  await call("back");
  expect(questions().at(-1)).toMatchObject({ kind: "final", address: shop("/order/confirm") });
  await close();
});
