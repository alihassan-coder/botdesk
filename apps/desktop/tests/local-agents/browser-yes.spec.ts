import { expect, test } from "@playwright/test";
import { program, Sites } from "./browser-site";

/*
 * What a person agreed to is what's done, and nothing else (ADR 0058), with a real Chrome: on the row that was on the
 * card, with all that goes along on the card.
 */

const row = (number: number, who: string) => `<tr><td>Invoice ${number}</td><td>${who}</td><td><button type="button" onclick="fetch('/delete/'+this.closest('tr').cells[0].innerText.slice(8),{method:'POST'})">Delete</button></td></tr>`;
const sites = new Sites({
  "/invoices": `<title>Invoices</title><h1>Invoices</h1><table>${row(1041, "Omar Aziz")}${row(1042, "Sara Khan")}${row(1043, "Zoë Lang")}</table>`,
  // As apps draw lists that aren't tables, with what's in them only told apart by its text.
  "/cards": `<title>Cards</title><h2>Saved cards</h2><div class="list">${["Work", "Home"].map((name) => `<div><div><b>${name}</b> card</div><div><button type="button" onclick="fetch('/remove/${name}',{method:'POST'})">Remove</button></div></div>`).join("")}</div>`,
  "/same": `<title>Same</title><ul>${["a", "b"].map((id) => `<li>Water, 6 bottles <button type="button" onclick="fetch('/remove/${id}',{method:'POST'})">Remove</button></li>`).join("")}</ul>`,
  // A mailbox: under the mouse a row shows its buttons in place of the time.
  "/hover": `<title>Mail</title><style>li:hover time{display:none} li button{position:absolute;left:300px;opacity:0.01} li:hover button{opacity:1}</style><ul><li>Sara Khan <time>10:24</time> <button type="button" title="Delete" onclick="fetch('/delete/sara',{method:'POST'})">Delete</button></li></ul>`,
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
  expect(questions()).toMatchObject([{ kind: "final", title: 'Click the "Delete" button, in: Invoice 1042, Sara Khan', where: "Invoice 1042, Sara Khan, under “Invoices”" }]);
  expect(sites.sent).toEqual(["POST /delete/1042"]);
  await close();

  const cards = await sites.visit(shop("/cards"));
  await cards.use("click", "Remove", { at: 1 });
  expect(cards.questions()[0].title).toBe('Click the "Remove" button, in: Home card');
  expect(sites.sent.at(-1)).toBe("POST /remove/Home");
  await cards.close();
});

for (const [how, change] of [
  ["the next one moved up into its place", "(() => { const { rows } = document.querySelector('table'); for (const cell of [0, 1]) rows[1].cells[cell].innerText = rows[2].cells[cell].innerText; rows[2].remove(); })()"],
  ["the list was drawn anew without it", "(() => { const list = document.querySelector('table'); list.rows[1].remove(); list.innerHTML = list.innerHTML; })()"],
  ["another took its name", "document.querySelectorAll('tr')[1].cells[1].innerText = 'Eve Stone'"],
] as const) {
  test(`a yes for one row presses nothing when ${how} while the card waited`, async () => {
    const { use, close } = await sites.visit(shop("/invoices"), async (ask, tab) => (ask.kind === "final" && (await tab.look(change)), true));
    expect(await use("click", "Delete", { at: 1 })).toMatchObject({ isError: true, text: expect.stringContaining("changed meanwhile") });
    expect(sites.sent).toEqual([]);
    await close();
  });
}

test("the same row is found again when the list was drawn anew, or another one is gone", async () => {
  const change = "(() => { const list = document.querySelector('table'); list.rows[0].remove(); list.innerHTML = list.innerHTML; })()";
  const { use, close } = await sites.visit(shop("/invoices"), async (ask, tab) => (ask.kind === "final" && (await tab.look(change)), true));
  expect((await use("click", "Delete", { at: 1 })).isError).toBe(false);
  expect(sites.sent).toEqual(["POST /delete/1042"]);
  await close();
});

test("two that can't be told apart: the card says so, and when one goes nothing is pressed", async () => {
  let gone = false;
  const { use, questions, close } = await sites.visit(shop("/same"), async (ask, tab) => (gone && ask.kind === "final" && (await tab.look("document.querySelector('li').remove()")), true));
  await use("click", "Remove", { at: 1 });
  expect(questions()[0].where).toContain("2 on this page read just the same. This is number 2 from the top");
  expect(sites.sent).toEqual(["POST /remove/b"]);
  gone = true;
  expect((await use("click", "Remove", { at: 1 })).isError).toBe(true);
  expect(sites.sent).toHaveLength(1);
  await close();
});

test("a row that shows its buttons only under the mouse is still the same row", async () => {
  const { use, questions, close } = await sites.visit(shop("/hover"));
  expect(await use("click", "Delete")).toMatchObject({ isError: false });
  expect([questions()[0].where, sites.sent]).toEqual(["Sara Khan 10:24", ["POST /delete/sara"]]);
  await close();
});

test("a page that changes the row right under the press doesn't get it", async () => {
  const { tab, use, close } = await sites.visit(shop("/invoices"));
  // The very moment the mouse goes down, before the button hears of it.
  await tab.look("document.querySelector('table').addEventListener('mouseover', () => setTimeout(() => { document.querySelectorAll('tr')[1].cells[0].innerText = 'Invoice 1043' }), { once: true })");
  expect((await use("click", "Delete", { at: 1 })).isError).toBe(true);
  expect(sites.sent).toEqual([]);
  await close();
});
