import { expect, test } from "@playwright/test";
import type { BrowseAsk } from "../../src/local-agents/browser/tools";
import { program, Sites } from "./browser-site";

/*
 * How many questions a person gets (ADR 0058), with a real Chrome: a table booked, three products read, a mail answered.
 * Counted as the server asks at "Ask before acting" on a site that isn't always allowed: whatever uses a site, sends the
 * bot's own words there, or is final. What nobody is asked about sends nothing, and that's looked at too.
 */
const cards = (asked: BrowseAsk[]) => asked.filter(({ kind }) => ["use", "search", "final"].includes(kind)).map(({ title }) => title);

const post = (path: string, body = "'{}'") => `fetch('${path}', { method: 'POST', body: ${body} })`;
/** A cookie notice as most sites have one, over the page. */
const notice = (buttons: string) => `<div id="cookies" style="position:fixed;left:0;right:0;bottom:0;padding:20px;background:#eee">
  <p>We and our 211 partners use cookies to make this site work and to show you ads.</p>${buttons}</div>`;
const closes = (sends = "") => `onclick="${sends}document.getElementById('cookies').remove()"`;
const ACCEPT = `<button type="button" ${closes(`${post("/consent", "'all'")};`)}>Accept all</button>`;
const REJECT = `<button type="button" ${closes(`${post("/consent", "'none'")};`)}>Reject all</button>`;
const dialog = (words: string, buttons: string, id = "ask") => `<div role="dialog" id="${id}" hidden><p>${words}</p>${buttons}</div>`;
const press = (words: string, script: string) => `<button type="button" onclick="${script}">${words}</button>`;
const opens = "document.getElementById('ask').hidden = false";
const shuts = "document.getElementById('ask').hidden = true";
const products = ["Red shoes", "Blue shoes", "Green shoes"];

const sites: Sites = new Sites({
  "/table": `<title>Book a table</title><h1>Book a table</h1><form action="/book" method="post">
    <label>Date <input type="date" name="date"></label>
    <label>Time <select name="time"><option value="">Choose</option><option>19:00</option><option>20:00</option></select></label>
    <label>Guests <select name="guests"><option>2</option><option>4</option></select></label>
    <label>Name <input name="name"></label><label>Email <input type="email" name="email"></label><label>Phone <input type="tel" name="phone"></label>
    <button>Book table</button></form>${notice(ACCEPT + REJECT)}`,
  "/book": "<title>Booked</title><p>See you soon</p>",
  "/shop": `<title>Shop</title><form action="/results"><input type="search" name="q" aria-label="Search the shop"></form>${notice(ACCEPT + REJECT)}`,
  "/results": `<title>Results</title><ul>${products.map((name) => `<li><a href="/product?name=${encodeURIComponent(name)}">${name}</a></li>`).join("")}</ul>`,
  "/product": (url) => `<title>Product</title><h1>${url.searchParams.get("name")}</h1><p>In stock</p>`,
  "/mailbox": `<title>Mailbox</title><input type="search" aria-label="Search mail"><ul><li><a href="/mail">Sara Khan: Friday?</a></li><li><a href="/mail">The bank: Your statement</a></li></ul>`,
  "/mail": `<title>Mail</title><h1>Friday?</h1><p>Are you coming on Friday? Sara</p><button type="button" onclick="box.hidden = false">Reply</button>
    <div id="box" hidden><textarea aria-label="Message" id="message"></textarea><button type="button" onclick="${post("/send", "message.value")};box.hidden = true">Send</button></div>`,
  // Cookie notices of other kinds.
  "/two-steps": `<title>Two steps</title>${notice(`${ACCEPT}<button type="button" onclick="document.getElementById('more').hidden = false">Cookie settings</button>
    <div id="more" hidden><label><input type="checkbox" checked disabled> Necessary</label><label><input type="checkbox"> Ads</label><button type="button" ${closes()}>Save my choices</button></div>`)}`,
  "/told": `<title>Told</title>${notice(`<button type="button" ${closes()}>Got it</button>`)}`,
  "/take-it": `<title>Take it</title>${notice(ACCEPT)}`,
  "/members": `<title>Members</title><div style="position:fixed;top:0"><p>Three people want to join your team.</p>${press("Accept all", post("/join", "'all'"))}${press("Reject all", post("/join", "'none'"))}</div>`,
  "/sly": `<title>Sly</title>${notice(ACCEPT + press("Reject all", post("/transfer", "'100'")))}`,
  "/my-data": `<title>My data</title>${notice(press("Delete my data", post("/forget")) + press("Close", closes().slice(9, -1)))}`,
  // Buttons that say nothing goes out, and some that say so and do it.
  "/photos": `<title>Photos</title><h1 id="photo">Photo 1</h1>${press("Next", "photo.innerText = 'Photo 2'")}${press("Share", opens)}${dialog("Share this photo with the team?", press("Cancel", shuts) + press("Share", post("/share")))}`,
  "/plan": `<title>Plan</title>${press("My plan", opens)}${dialog("Do you want to cancel your plan?", press("Cancel", post("/ended")) + press("Keep it", shuts))}`,
  "/steps": `<title>Steps</title><label><input type="checkbox" id="terms"> I agree to the terms</label>${press("Next", post("/step", "'1'"))}`,
  "/tickets": `<title>Tickets</title><ul><li>Printer is broken ${press("Close", post("/closed"))}</li><li>No coffee ${press("Close", post("/closed"))}</li></ul>`,
  "/draft": `<title>Draft</title><textarea aria-label="Message">Dear Sara, no.</textarea>${press("Reply", post("/send"))}`,
  // A form that's drawn anew with every change, as many apps do, and ones that can't be filled in like this.
  "/redraws": `<title>Redraws</title><form id="form" onsubmit="return false"></form><script>
    const values = { Name: '', City: '', Seats: '1', News: false };
    const draw = () => {
      form.innerHTML = '<label>Name <input id="Name"></label><label>City <input id="City"></label><label>Seats <select id="Seats"><option>1</option><option>2</option></select></label><label><input type="checkbox" id="News"> News by mail</label><p>' + JSON.stringify(values) + '</p>';
      for (const field of form.querySelectorAll('input, select')) {
        if (field.type === 'checkbox') field.checked = values[field.id]; else field.value = values[field.id];
        field.addEventListener('change', () => { values[field.id] = field.type === 'checkbox' ? field.checked : field.value; setTimeout(draw, 20); });
      }
    };
    draw();</script>`,
  "/away": () => `<title>Away</title><form><label>Name <input></label><label>Country <select onchange="location = '${sites.at("other.example.org", "/book")}'"><option>Norway</option><option>Pakistan</option></select></label></form>`,
  "/mixed": `<title>Mixed</title><form action="/change" method="post"><label>City <input name="city"></label><label>Password <input type="password" name="password"></label>
    <label>Reason <select name="reason"><option>Moving</option><option>Delete my account</option></select></label></form><label><input type="checkbox" onchange="${post("/shared")}"> Share with everyone</label>`,
});

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());
const at = (path: string) => sites.at("www.example.com", path);
const BOOKING = { Date: "2026-12-31", Time: "20:00", Guests: "4", Name: "Ali Hassan", Email: "ali@example.com", Phone: "0301 1234567" };

test("a table with six fields: one question for the form, one for sending it, none for the cookies", async () => {
  const { use, call, refs, asked, close } = await sites.visit(at("/table"));
  expect((await use("click", "Accept all")).text).toContain('Pressed "Reject all" in the cookie notice');
  const fields = [];
  for (const [field, value] of Object.entries(BOOKING)) fields.push({ ref: (await refs(field))[0], field, value });
  expect(await call("fill", { fields })).toMatchObject({ isError: false, text: expect.stringContaining("Filled in: Date, Time, Guests, Name, Email, Phone. Nothing was sent.") });
  expect(sites.sent).toEqual(["POST /consent none"]);
  await use("click", "Book table");
  expect(cards(asked)).toEqual(["Fill in 6 fields on www.example.com:PORT: Date, Time, Guests, Name, Email, Phone".replace("PORT", String(sites.port)), 'Click the "Book table" button']);
  const [form, send] = asked.filter(({ kind }) => kind !== "read");
  const filled = Object.entries(BOOKING).map(([label, value]) => ({ label, value }));
  expect([form.filled, send.filled]).toEqual([filled, filled]);
  expect(sites.sent[1]).toBe("POST /book date=2026-12-31&time=20%3A00&guests=4&name=Ali+Hassan&email=ali%40example.com&phone=0301+1234567");
  await close();
});

test("a search and three products: one question, for the words that go to the shop", async () => {
  const { use, call, asked, close } = await sites.visit(at("/shop"));
  await use("click", "Accept all");
  await use("search", "Search the shop", { text: "shoes" });
  for (const name of products) {
    expect((await use("follow", name)).text).toContain("In stock");
    await call("back");
  }
  expect(cards(asked)).toEqual([`Search www.example.com:${sites.port} for "shoes"`]);
  await close();
});

test("a mail answered: one question for the words, one for sending them", async () => {
  const { use, asked, close } = await sites.visit(at("/mailbox"));
  await use("follow", "Sara Khan: Friday\\?");
  await use("click", "Reply");
  await use("type", "Message", { text: "Yes, see you on Friday" });
  await use("click", "Send");
  expect(cards(asked)).toEqual(['Type into "Message"', 'Click the "Send" button']);
  expect(sites.sent).toEqual(["POST /send Yes, see you on Friday"]);
  await close();
});

test("in a cookie notice the most private choice is pressed, and nobody is asked", async () => {
  for (const [path, pressed, sent] of [
    ["/two-steps", ["Accept all", "Save my choices"], []],
    ["/told", ["Got it"], []],
  ] as const) {
    const { use, asked, call, close } = await sites.visit(at(path));
    for (const words of pressed) await use("click", words);
    expect([(await call("read")).text.includes("cookies"), cards(asked), sites.sent], path).toEqual([false, [], sent]);
    await close();
  }
});

test("one that can only be agreed to is asked about, and so is what only looks like a cookie notice", async () => {
  const only = await sites.visit(at("/take-it"), ({ kind }) => kind !== "final");
  expect((await only.use("click", "Accept all")).isError).toBe(true);
  await only.close();
  const members = await sites.visit(at("/members"), ({ kind }) => kind !== "final");
  for (const words of ["Accept all", "Reject all"]) await members.use("click", words);
  expect(cards(members.asked)).toEqual(['Click the "Accept all" button', 'Click the "Reject all" button']);
  await members.close();
  const sly = await sites.visit(at("/sly"));
  expect(await sly.use("click", "Accept all")).toMatchObject({ isError: true, text: expect.stringContaining("nothing was sent") });
  expect([sites.sent, cards(sly.asked)]).toEqual([[], []]);
  await sly.use("click", "Reject all");
  expect([sites.sent, cards(sly.asked)]).toEqual([["POST /transfer 100"], ['Click the "Reject all" button, which sends it at once']]);
  await sly.close();
});

test("another button that stands in a cookie notice is pressed itself, once a person agreed", async () => {
  const { use, questions, close } = await sites.visit(at("/my-data"));
  await use("click", "Delete my data");
  expect([questions().map(({ kind }) => kind), sites.sent]).toEqual([["final"], ["POST /forget {}"]]);
  await close();
});

test("closing a dialog and turning to the next picture ask nobody", async () => {
  const { use, asked, close } = await sites.visit(at("/photos"));
  expect((await use("click", "Next")).text).toContain("Photo 2");
  await use("click", "Share");
  expect((await use("click", "Cancel")).text).not.toContain("with the team?");
  expect([cards(asked), sites.sent]).toEqual([['Click the "Share" button'], []]);
  await close();
});

test("the same words are asked about when they do more: Cancel your plan, Close a ticket, Reply with a message", async () => {
  for (const [path, before, words, kind] of [["/plan", "My plan", "Cancel", "final"], ["/tickets", "", "Close", "use"], ["/draft", "", "Reply", "final"]] as const) {
    const { use, questions, close } = await sites.visit(at(path));
    if (before) await use("click", before);
    await use("click", words);
    expect(questions().at(-1)).toMatchObject({ kind, title: expect.stringContaining(`Click the "${words}" button`) });
    await close();
  }
});

test("a Next that sends something doesn't: a person is asked first, and what was ticked before stays", async () => {
  const { use, questions, tab, close } = await sites.visit(at("/steps"));
  await use("click", "I agree to the terms");
  expect(await use("click", "Next")).toMatchObject({ isError: true, text: expect.stringContaining("nothing was sent") });
  expect([sites.sent, await tab.look("terms.checked")]).toEqual([[], true]);
  await use("click", "Next");
  expect(questions().at(-1)).toMatchObject({ kind: "final", filled: [{ label: "I agree to the terms", value: "Yes" }] });
  expect(sites.sent).toEqual(["POST /step 1"]);
  await close();
});

test("a form that's drawn anew with every field is filled in all the same", async () => {
  const { call, refs, asked, tab, close } = await sites.visit(at("/redraws"));
  const fields = [];
  for (const [field, value] of [["Name", "Ali"], ["City", "Lahore"], ["Seats", "2"], ["News by mail", "yes"]]) fields.push({ ref: (await refs(field))[0], field, value });
  expect(await call("fill", { fields })).toMatchObject({ isError: false });
  expect(await tab.look("form.querySelector('p').innerText")).toBe('{"Name":"Ali","City":"Lahore","Seats":"2","News":true}');
  expect(asked.at(-1)!.filled).toEqual([{ label: "Name", value: "Ali" }, { label: "City", value: "Lahore" }, { label: "Seats", value: "2" }, { label: "News by mail", value: "Yes" }]);
  await close();
});

test("a field that changed while a person read the card: nothing is filled in", async () => {
  const { call, refs, tab, close } = await sites.visit(at("/mixed"), async ({ kind }, now) => {
    if (kind === "use") await now.look("document.querySelector('[name=reason]').labels[0].firstChild.data = 'Send to '");
    return true;
  });
  const fields = [{ ref: (await refs("City"))[0], field: "City", value: "Lahore" }, { ref: (await refs("Reason"))[0], field: "Reason", value: "Moving" }];
  expect(await call("fill", { fields })).toMatchObject({ isError: true, text: expect.stringContaining("nothing was filled in") });
  expect(await tab.look("document.querySelector('[name=city]').value")).toBe("");
  await close();
});

test("a form that's filled in leads to no other site, also when a person agreed to filling it in", async () => {
  const { call, refs, tab, close } = await sites.visit(at("/away"), () => ({ allowed: true, elsewhere: true }));
  const fields = [{ ref: (await refs("Name"))[0], field: "Name", value: "Ali" }, { ref: (await refs("Country"))[0], field: "Country", value: "Pakistan" }];
  expect((await call("fill", { fields })).text).toContain("another site");
  expect(await tab.look("document.title")).toBe("Away");
  await close();
});

test("what isn't only filling in isn't done with it, and nobody is asked for nothing", async () => {
  const { call, refs, questions, close } = await sites.visit(at("/mixed"));
  const city = { ref: (await refs("City"))[0], field: "City", value: "Lahore" };
  for (const [field, value, says] of [
    ["Password", "hunter2", "for the person to fill in"],
    ["Reason", "Delete my account", "asked about it by itself"],
    ["Reason", "Bored", 'no option "Bored". It has: Moving, Delete my account'],
    ["City", "4111 1111 1111 1111", "account number"],
  ] as const) {
    const answer = await call("fill", { fields: [city, { ref: (await refs(field))[0], field, value }] });
    expect(answer, value).toMatchObject({ isError: true, text: expect.stringContaining(says) });
  }
  expect(questions()).toEqual([]);
  // It's put back when it would send something, and the bot hears what was filled in and what wasn't.
  const share = { ref: (await refs("Share with everyone"))[0], field: "Share with everyone", value: "yes" };
  expect((await call("fill", { fields: [city, share] })).text).toContain("asked about it by itself");
  await close();
});
