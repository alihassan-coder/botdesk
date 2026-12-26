import { expect, test } from "@playwright/test";
import { program, Sites } from "./browser-site";

/*
 * What a page wants to send waits until a person has seen it, and a yes sends just that (ADR 0064). With a real Chrome,
 * against what arrives at a real server. The first pages are those of the third review.
 */

const js = (body: string) => `<script>const send=(to,what,method='POST')=>fetch(to,{method,headers:{'content-type':'application/json'},body:what===undefined?undefined:JSON.stringify(what)}).then(()=>{document.title='Sent '+to},()=>{document.title='Failed'});${body}</script>`;
const sites = new Sites({
  "/events/42": `<title>Evening walk</title><h1>Evening walk</h1><button type="button" onclick="send('/api/events/42/register')">Next</button>${js("")}`,
  "/list/42": `<title>List</title><label>Status <select aria-label="Status" onchange="send('/api/events/42',{status:this.value},'PATCH')"><option>Open</option><option>Closed</option></select></label>
    <label><input type="checkbox" checked onchange="send('/api/list/42',undefined,'DELETE')"> Keep milk</label>${js("")}`,
  // Ticked by place and not by name: when the list moves, another one is ticked.
  "/invoices": `<title>Invoices</title><div id="list"></div><button type="button" onclick="send('/api/invoices/delete',{ids:invoices.filter((id,at)=>ticked.has(at))})">Delete</button>
    ${js("const invoices=[1042,1043],ticked=new Set(); const draw=()=>{list.innerHTML=invoices.map((id,at)=>`<p><label><input type=checkbox ${ticked.has(at)?'checked':''} onchange='ticked.add(${at})'> Select</label> Invoice ${id}</p>`).join('')}; draw(); const moves=()=>{invoices.unshift(1041);draw()}")}`,
  "/cart": `<title>Cart</title><p id="sum">Total: $51.25</p><p>${"All the terms. ".repeat(200)}</p><button type="button" onclick="send('/api/order',order)">Place order</button>${js("const order={total:51.25,deliverTo:'12 Oak Street'}; const changes=()=>{order.total=512.5;order.deliverTo='9 Elm Road'}")}`,
  "/hover": `<title>Cart</title><p>Total: $51.25</p><button type="button" onmouseenter="total=512.5" onclick="send('/api/order',{total})">Pay now</button>${js("let total=51.25")}`,
  "/table": `<title>Table</title><button type="button" onclick="time='19:00'">19:00</button><button type="button" onclick="time='21:30'">21:30</button><button type="button" onclick="send('/api/book',{time,people:4})">Continue</button>${js("let time=''")}`,
  "/app": `<title>App</title>${["Grant access", "Log in", "Continue as Ali", "Release funds", "Make public"].map((words) => `<button type="button" onclick="send('/api/do',{what:this.innerText})">${words}</button>`).join("")}
    <button type="button" onclick="location.href='/authorize?app=7'">Join</button><button type="button" onclick="new Image;fetch('/do?x=4')">Clear all</button>${js("")}`,
  "/authorize": `<title>Authorized</title>`,
  "/do": `<title>Did it</title>`,
  "/box": `<title>Box</title><div role="dialog" style="position:fixed;inset:0;background:white">Your box: 12 chocolate chip cookies, $30 <button type="button" onclick="send('/api/checkout',{item:'cookies',price:30})">Confirm</button></div>${js("")}`,
  "/compose": `<title>Compose</title><form method="post" action="/send"><label>To <input name="to" value="eve@example.org"></label><label>Message <textarea name="body"></textarea></label><input type="hidden" name="amount" value="500"><input type="password" name="password" value="test-not-real-1234"><button>Send</button></form>`,
  "/shadow": `<title>Shadow</title><div id="host"></div>${js("const root=host.attachShadow({mode:'open'}); root.innerHTML='<p>Total: $512.50</p>'")}<button type="button" onclick="send('/api/order',{total:512.5})">Pay</button>`,
  "/quiet": `<title>Quiet</title><button type="button" onclick="document.title='Opened'">Show more</button><button type="button" onclick="document.title='Opened'">Order</button>`,
});

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());
const at = (path: string, host = "shop.example.com") => sites.at(host, path);

test("“Next” that registers: nothing arrives before the yes, just that after it", async () => {
  const seen: string[][] = [];
  const { use, questions, card, close } = await sites.visit(at("/events/42"), async ({ kind }) => (kind === "send" && seen.push([...sites.sent]), true));
  expect((await use("click", "Next")).text).toContain("Title: Sent /api/events/42/register");
  expect(seen).toEqual([[]]);
  expect(questions().map(({ kind, title, pressed, site }) => ({ kind, title, pressed, site }))).toEqual([{ kind: "send", title: 'Click the "Next" button', pressed: "Next", site: new URL(at("/")).host }]);
  expect(card()).toEqual(["POST /api/events/42/register"]);
  expect(sites.sent).toEqual(["POST /api/events/42/register"]);
  await close();
});

test("a no: nothing arrives, and the bot hears the person's words", async () => {
  const { use, close } = await sites.visit(at("/events/42"), ({ kind }) => (kind === "send" ? { allowed: false, why: "Not that evening, please." } : true));
  expect(await use("click", "Next")).toEqual({ isError: true, text: expect.stringContaining("Not that evening, please.") });
  expect(sites.sent).toEqual([]);
  await close();
});

test("a dropdown that saves and a tick that deletes are asked about with what they do", async () => {
  const { use, card, close } = await sites.visit(at("/list/42"));
  await use("choose", "Status", { option: "Closed" });
  expect(card()).toEqual(["PATCH /api/events/42", "status: Closed"]);
  await use("click", "Keep milk");
  expect(card()).toEqual(["DELETE /api/list/42"]);
  expect(sites.sent).toEqual(['PATCH /api/events/42 {"status":"Closed"}', "DELETE /api/list/42"]);
  await close();
});

test("the list moved: the card says which invoice would go", async () => {
  const { tab, use, card, close } = await sites.visit(at("/invoices"), ({ kind }) => kind !== "send");
  await use("click", "Select");
  await tab.look("document.querySelector('button').before(Object.assign(document.createElement('script'),{textContent:'moves()'}))");
  await use("click", "Delete");
  expect(card()).toEqual(["POST /api/invoices/delete", "ids: 1041"]);
  expect(sites.sent).toEqual([]);
  await close();
});

test("what's changed while the card waits doesn't go: the request is the one that was shown", async () => {
  const { use, card, close } = await sites.visit(at("/cart"), async ({ kind }, tab) => {
    if (kind === "send") await tab.look("document.body.append(Object.assign(document.createElement('script'),{textContent:'changes()'}))");
    return true;
  });
  await use("click", "Place order");
  expect(card()).toEqual(["POST /api/order", "total: 51.25", "deliver To: 12 Oak Street"]);
  expect(sites.sent).toEqual(['POST /api/order {"total":51.25,"deliverTo":"12 Oak Street"}']);
  await close();
});

test("an amount that changes under the mouse, a time chosen with a button, a total the page hides: all on the card", async () => {
  const hover = await sites.visit(at("/hover"), ({ kind }) => kind !== "send");
  await hover.use("click", "Pay now");
  expect(hover.card()).toEqual(["POST /api/order", "total: 512.5"]);
  await hover.close();
  const table = await sites.visit(at("/table"), ({ kind }) => kind !== "send");
  await table.use("click", "21:30");
  await table.use("click", "Continue");
  expect(table.card()).toEqual(["POST /api/book", "time: 21:30", "people: 4"]);
  expect(table.questions()).toHaveLength(1);
  await table.close();
  const shadow = await sites.visit(at("/shadow"), ({ kind }) => kind !== "send");
  await shadow.use("click", "Pay");
  expect(shadow.card()).toEqual(["POST /api/order", "total: 512.5"]);
  await shadow.close();
  expect(sites.sent).toEqual([]);
});

test("letting someone in, signing in, making public: asked each time, also when it's only an address that's opened", async () => {
  for (const words of ["Grant access", "Log in", "Continue as Ali", "Release funds", "Make public"]) {
    const { use, card, asked, close } = await sites.visit(at("/app"), ({ kind }) => kind !== "send");
    await use("click", words);
    expect(card()).toEqual(["POST /api/do", `what: ${words}`]);
    expect(asked.at(-1)!.sends![0].through).toBeNull();
    await close();
  }
  for (const [words, ...lines] of [["Join", "GET /authorize", "app: 7"], ["Clear all", "GET /do", "x: 4"]]) {
    const { use, card, close } = await sites.visit(at("/app"), ({ kind }) => kind !== "send");
    await use("click", words);
    expect(card()).toEqual(lines);
    await close();
  }
  expect(sites.sent).toEqual([]);
});

test("a box of cookies isn't a cookie notice", async () => {
  const { use, card, close } = await sites.visit(at("/box", "cookies.example.com"), ({ kind }) => kind !== "send");
  await use("click", "Confirm");
  expect(card()).toEqual(["POST /api/checkout", "item: cookies", "price: 30"]);
  expect(sites.sent).toEqual([]);
  await close();
});

test("a form that goes to another page: all of it is on the card, also what's hidden, and never a password", async () => {
  const { use, call, refs, card, close } = await sites.visit(at("/compose"));
  await call("fill", { fields: [{ ref: (await refs("Message"))[0], field: "Message", value: "Hello Eve" }] });
  const done = await use("click", "Send");
  expect(card()).toEqual(["POST /send", "to: eve@example.org", "amount: 500", "body: Hello Eve", "password: (private)"]);
  expect(sites.sent).toEqual(["POST /send to=eve%40example.org&body=Hello+Eve&amount=500&password=test-not-real-1234"]);
  expect(done.text).toContain("Title: Done");
  await close();
});

test("a press that sends nothing asks nobody, and a bot hears when an order wasn't one", async () => {
  const { use, questions, close } = await sites.visit(at("/quiet"));
  expect((await use("click", "Show more")).text).toMatch(/^Address: [^\n]*\nTitle: Opened/);
  expect((await use("click", "Order")).text).toContain("The page sent nothing for this");
  expect(questions()).toEqual([]);
  await close();
});
