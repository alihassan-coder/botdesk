import { expect, test } from "@playwright/test";
import { program, settle, Sites } from "./browser-site";

/*
 * What's final and doesn't look like it (ADR 0058), with a real Chrome: a dropdown that sends its form, a box that saves
 * when it's ticked, "OK" in a page's own dialog. Nobody is asked about the rest of what a bot does on a site that's
 * always allowed, so none of these may be done like the rest.
 */

const listens = (script: string) => `<script>${script}</script>`;
const post = (path: string) => `fetch('${path}', { method: 'POST', body: '{}' })`;
const dialog = (words: string, buttons: string) => `<div role="dialog" id="ask" hidden><p>${words}</p>${buttons}</div>`;
const sure = (question: string) => `<title>Sure</title><ul><li>Budget.xlsx <button type="button" onclick="if (confirm('${question}')) ${post("/gone").replaceAll('"', "'")}">Delete</button></li></ul>`;
const sites: Sites = new Sites({
  "/country": `<title>Country</title><form action="/change-country" method="post"><label>Country <select name="country"><option>Norway</option><option>Pakistan</option></select></label></form>
    ${listens("document.querySelector('select').addEventListener('change', (event) => event.target.form.submit())")}`,
  "/settings": `<title>Settings</title><label>Who sees it <select id="who"><option>Only me</option><option>Everyone</option></select></label><label><input type="checkbox" id="mails"> Mails for all</label><label>Due <input type="date" id="due" value="2026-01-01"></label>
    ${listens(`for (const field of document.querySelectorAll('select, input')) field.addEventListener('change', () => setTimeout(() => { fetch('/save', { method: 'POST', body: field.id + '=' + (field.type === 'checkbox' ? field.checked : field.value) }) }, 150))`)}`,
  "/slow": `<title>Slow</title><label>Who sees it <select><option>Only me</option><option>Everyone</option></select></label>${listens(`document.querySelector('select').addEventListener('change', () => setTimeout(() => ${post("/save")}, 1500))`)}`,
  "/list": `<title>List</title><label>Sort <select id="sort"><option>Newest</option><option>Cheapest</option></select></label><label>Size <select id="size"><option>Any</option><option>42</option></select></label><p id="found">All</p>
    ${listens("sort.onchange = () => { location = '/list?sort=cheap' }; size.onchange = async () => { navigator.sendBeacon('/analytics/collect', 'x'); await fetch('/api/search', { method: 'POST', body: '{\"size\":42}' }); found.innerText = 'Two shoes' }")}`,
  "/files": `<title>Files</title><ul><li>Budget.xlsx <button type="button" onclick="ask.hidden = false">Remove</button></li><li>Notes.txt <button type="button" onclick="ask.hidden = false">Remove</button></li></ul>
    ${dialog("Are you sure?", `<button type="button" onclick="ask.hidden = true">No</button><button type="button" onclick="${post("/removed").replaceAll('"', "'")};ask.hidden = true">Yes</button>`)}`,
  "/leave": `<title>Leave</title><button type="button" onclick="ask.hidden = false">Next</button>${dialog("Your plan ends today. Cancel it?", `<button type="button" onclick="${post("/ended")}">OK</button>`)}`,
  "/news": `<title>News</title><button type="button" onclick="ask.hidden = false">Weather</button>${dialog("It rains today.", `<button type="button" onclick="ask.hidden = true">OK</button>`)}`,
  "/bank": `<title>Bank</title><form action="/transfer" method="get"><label>To <input name="to" value="Eve"></label><label>How much <input name="amount" value="100"></label><button>Go</button></form>`,
  "/do": `<title>Do</title><form action="/items" method="get"><input type="hidden" name="action" value="delete"><label>Item <input name="item" value="7"></label><button>Go</button></form>`,
  "/find": `<title>Find</title><form action="/items" method="get"><label>From <input name="from" value="Oslo"></label><label>To <input name="to" value="Lahore"></label><button>Go</button></form>`,
  "/dead": `<title>Order</title><form action="/hangs-up" method="post"><label>Pay with <select name="with"><option>Card</option><option>Buy now</option></select></label><button>Place order</button></form>
    ${listens("document.querySelector('select').addEventListener('change', (event) => event.target.form.submit())")}`,
  "/hangs-up": () => null,
  "/short": () => ({ redirect: sites.at("other.example.org", "/confirm?order=7") }),
  "/start": `<title>Start</title><form action="/short" method="get"><input type="search" name="q"><button>Go</button></form><button type="button" onclick="location = '/account/delete'">Go on</button><form action="/buy" method="post"><button>Place order</button></form>`,
  "/buy": () => ({ redirect: "/order/confirm" }),
  "/items": `<title>Items</title><p>Items</p>`,
  "/sends": `<title>Sends</title><form id="form" action="/order" method="post"></form><button type="button" onclick="document.getElementById('form').submit()">Go on</button>`,
  "/icons": `<title>Icons</title>${['<svg width="20" height="20"><title>Delete</title><path d="M0 0h20v20H0z"/></svg>', '<i title="Delete">x</i> Item', '<img alt="Delete" width="20" height="20"> Tidy up', '<span aria-label="Delete">D</span>'].map((icon, at) => `<button type="button" id="i${at}">${icon}</button>`).join("")}`,
  "/sure": sure("Are you sure you want to delete this?"),
  "/sure-of-all": sure("This deletes all 40 files of the team. Go on?"),
});

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());
const shop = (path: string) => sites.at("shop.example.com", path);

test("a dropdown that sends its form: nothing goes out until a person agreed to it as something final", async () => {
  const { use, questions, tab, close } = await sites.visit(shop("/country"));
  const first = await use("choose", "Country", { option: "Pakistan" });
  expect(first).toMatchObject({ isError: true, text: expect.stringContaining("nothing was sent") });
  expect([sites.sent, await tab.look("document.querySelector('select').value")]).toEqual([[], "Norway"]);
  expect((await use("choose", "Country", { option: "Pakistan" })).isError).toBe(false);
  expect(questions().map(({ kind }) => kind)).toEqual(["use", "final"]);
  expect(questions()[1].title).toContain("sends it at once");
  expect(sites.sent).toEqual(["POST /change-country country=Pakistan"]);
  await close();
});

test("a dropdown, a box and a date that save when they change are final too", async () => {
  const { use, questions, tab, close } = await sites.visit(shop("/settings"));
  const state = () => tab.look("[who.value, mails.checked, due.value]");
  for (const [name, words, args, sent] of [
    ["choose", "Who sees it", { option: "Everyone" }, "POST /save who=Everyone"],
    ["click", "Mails for all", {}, "POST /save mails=true"],
    ["type", "Due", { text: "2026-12-31" }, "POST /save due=2026-12-31"],
  ] as const) {
    const [before, asked, had] = [await state(), questions().length, sites.sent.length];
    expect(await use(name, words, args), words).toMatchObject({ isError: true, text: expect.stringContaining("nothing was sent") });
    await settle(400);
    expect([await state(), sites.sent.length], words).toEqual([before, had]);
    expect((await use(name, words, args)).isError, words).toBe(false);
    await settle(400);
    expect([questions().slice(asked).map(({ kind }) => kind), sites.sent.at(-1)], words).toEqual([["use", "final"], sent]);
  }
  await close();
});

test("one that saves a while later doesn't get through either, and the bot hears of it", async () => {
  const { use, call, close } = await sites.visit(shop("/slow"));
  await use("choose", "Who sees it", { option: "Everyone" });
  await settle(2_000);
  expect(sites.sent).toEqual([]);
  expect((await call("read")).text).toContain("nothing was sent");
  await close();
});

test("a dropdown that only sorts or searches needs no more than before", async () => {
  const { use, questions, close } = await sites.visit(shop("/list"));
  expect((await use("choose", "Sort", { option: "Cheapest" })).text).toContain("/list?sort=cheap");
  expect((await use("choose", "Size", { option: "42" })).text).toContain("Two shoes");
  expect(questions().map(({ kind }) => kind)).toEqual(["use", "use"]);
  await close();
});

test("Yes in a page's own dialog is as final as what opened it, and the card says which that was", async () => {
  const { use, questions, close } = await sites.visit(shop("/files"));
  await use("click", "Remove", { at: 1 });
  await use("click", "Yes");
  expect(questions().map(({ kind }) => kind)).toEqual(["final", "final"]);
  expect(questions()[1]).toMatchObject({ title: 'Click the "Yes" button, in: Are you sure?', just_before: "Clicked “Remove”, in: Notes.txt" });
  expect(sites.sent).toEqual(["POST /removed {}"]);
  await close();
});

test("OK is final by what its dialog says, and not when it only closes news", async () => {
  const leave = await sites.visit(shop("/leave"));
  await leave.use("click", "Next");
  await leave.use("click", "OK");
  expect(leave.questions().map(({ kind }) => kind)).toEqual(["final"]); // nobody is asked about a "Next" that sends nothing
  await leave.close();
  const news = await sites.visit(shop("/news"));
  await news.use("click", "Weather");
  await news.use("click", "OK");
  expect(news.questions().map(({ kind }) => kind)).toEqual(["use", "use"]);
  await news.close();
});

test("a form that's sent as an address is final when that address, or what's hidden in it, does something", async () => {
  for (const [path, kind] of [["/bank", "final"], ["/do", "final"], ["/find", "use"]] as const) {
    const { use, questions, close } = await sites.visit(shop(path));
    await use("click", "Go");
    expect(questions().map((each) => each.kind), path).toEqual([kind]);
    await close();
  }
});

test("a button that says nothing of it doesn't send a form", async () => {
  const { use, questions, close } = await sites.visit(shop("/sends"));
  expect(await use("click", "Go on")).toMatchObject({ isError: true, text: expect.stringContaining("nothing was sent") });
  expect(sites.sent).toEqual([]);
  await use("click", "Go on");
  expect(questions().map(({ kind }) => kind)).toEqual(["use", "final"]);
  expect(sites.sent).toEqual(["POST /order"]);
  await close();
});

test("a question of the page gets a yes only when it says no more than the card did", async () => {
  const { use, questions, close } = await sites.visit(shop("/sure"));
  await use("click", "Delete");
  expect([questions().length, sites.sent]).toEqual([1, ["POST /gone {}"]]);
  await close();

  const all = await sites.visit(shop("/sure-of-all"));
  expect((await all.use("click", "Delete")).text).toContain("all 40 files");
  expect(sites.sent).toHaveLength(1);
  await all.use("click", "Delete");
  expect(all.questions()[1].the_page_asks).toBe("This deletes all 40 files of the team. Go on?");
  expect(sites.sent).toHaveLength(2);
  await all.close();
});

test("what went out before something went wrong isn't said to have failed: it may have been done", async () => {
  for (const [name, words, args] of [["click", "Place order", {}], ["choose", "Pay with", { option: "Buy now" }]] as const) {
    const { use, close } = await sites.visit(shop("/dead"));
    const { isError, text } = await use(name, words, args);
    expect([isError, new Set(sites.sent).size], words).toEqual([true, 1]); // Chrome may knock twice
    expect(text, words).toContain("may have been done");
    expect(text, words).not.toMatch(/nothing was (?:done|sent)|try (?:once more|again)/i);
    await close();
    sites.sent.length = 0;
  }
});

test("an address, a search or a button that leads on to an address that does something: that one is asked by itself", async () => {
  const there = sites.at("other.example.org", "/confirm?order=7");
  for (const [name, words, args] of [["open", "", { url: shop("/short") }], ["search", "Go", { text: "shoes" }], ["click", "Go on", {}]] as const) {
    // Somebody said yes to it, so it may lead to any site.
    const { call, use, first, questions, close } = await sites.visit(shop("/start"), () => ({ allowed: true, elsewhere: true }));
    const to = name === "click" ? shop("/account/delete") : there;
    const searching = { ref: Number(first.text.match(/\[(\d+)\] search box/)![1]), text: "shoes" };
    const answer = name === "click" ? await use(name, words, args) : await call(name, name === "open" ? args : searching);
    expect(answer.text, name).toContain(to);
    expect(answer.text, name).toContain("wasn't opened");
    expect(sites.sent, name).toEqual([]);
    expect((await call("open", { url: to })).isError, name).toBe(false);
    expect(questions().at(-1), name).toMatchObject({ kind: "final", address: to });
    expect(sites.sent.splice(0), name).toHaveLength(1);
    await close();
  }
});

test("a final step may end at its own site's address for that, and going back to one is asked too", async () => {
  const { call, use, close } = await sites.visit(shop("/start"));
  expect((await use("click", "Place order")).text).toContain("/order/confirm");
  await call("open", { url: shop("/items") });
  const back = await call("back");
  expect(back).toMatchObject({ isError: true, text: expect.stringContaining("/order/confirm") });
  expect(sites.sent.filter((each) => each.includes("/order/confirm"))).toHaveLength(1);
  await close();
});

test("an icon that says Delete makes its button one, whatever else is on it", async () => {
  const { call, questions, close } = await sites.visit(shop("/icons"));
  const names = [...(await call("read")).text.matchAll(/\[(\d+)\] button "(.*)"/g)].map(([, ref, name]) => [Number(ref), name] as const);
  expect(names.map(([, name]) => name)).toEqual(["Delete", "x Item", "Tidy up", "D"]);
  for (const [ref, name] of names) await call("click", { ref, what: name });
  expect(questions().map(({ kind }) => kind)).toEqual(["final", "final", "final", "final"]);
  await close();
});
