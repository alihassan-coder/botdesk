import { expect, test } from "@playwright/test";
import type { BrowseAsk } from "../../src/local-agents/browser/tools";
import { program, Sites } from "./browser-site";

/*
 * What a card shows of a final step (ADR 0058), with a real Chrome: all that's sent along, whoever filled it in, and
 * what the page says about it. What can't be shown is said.
 */

const field = (label: string, name: string, more = "") => `<p><label>${label} <input name="${name}" ${more}></label></p>`;
const sites = new Sites({
  "/compose": (url) => `<title>Compose</title><h1>New message</h1><form method="post" action="/send" onsubmit="event.preventDefault();fetch('/send',{method:'POST',body:new FormData(this).get('body')})">
    ${field("To", "to", `value="${url.searchParams.get("to") ?? ""}"`)}${field("Copy to", "cc")}<p><label>Message <textarea name="body">${url.searchParams.get("body") ?? ""}</textarea></label></p>
    <p><label><select name="from"><option>me@example.com</option><option>shop@example.com</option></select> From</label></p>
    <p><label><input type="checkbox" name="copy" checked> Send me a copy</label> <label><input type="checkbox" name="urgent"> Urgent</label></p>
    <input type="hidden" name="signature" value="Greetings from the shop"><input type="hidden" name="csrf_token" value="q8Zr1T0mVx92LpKe77aQ"><input type="hidden" name="forward" value="true">
    ${field("Password", "password", 'type="password" value="not-for-anyone-1234"')}
    <button>Send</button></form>`,
  // One page that takes its steps away, and one that goes from page to page.
  "/wizard": `<title>Book</title><h1>Book a table</h1><div id="step"><p><label>Name <input id="name"></label></p><p><label>Guests <input id="guests"></label></p><button type="button" onclick="document.getElementById('step').innerHTML = '<p>Friday, 19:30, window table</p><button type=button onclick=&quot;fetch(\\'/book\\',{method:\\'POST\\'})&quot;>Confirm</button>'">Next step</button></div>`,
  "/address": `<title>Address</title><form action="/last" method="post">${field("Street", "street")}<button>Continue</button></form>`,
  "/last": `<title>Last step</title><main><h1>Almost there</h1><p>Total: $51.25</p><p id="clock">Held for 09:41</p><form action="/order" method="post"><button>Confirm</button></form></main><footer>About us</footer>
    <script>let left = 41; setInterval(() => { document.getElementById('clock').innerText = 'Held for 09:' + (left--) }, 300)</script>`,
  "/pay": `<title>Pay</title><form method="post" action="/order"><p>Donation</p><iframe src="/card" width="300" height="60"></iframe><button>Donate</button></form>`,
  "/card": `<title>Card</title><p>Card</p>`,
  "/long": `<title>Long</title><main><form method="post" action="/order"><p>${"All the terms. ".repeat(300)}</p><button>Accept</button></form></main>`,
});

test.beforeAll(async () => {
  test.skip(program === null, "No Chrome on this machine");
  await sites.start();
});
test.beforeEach(() => void (sites.sent.length = 0));
test.afterAll(() => sites.stop());
const shop = (path: string) => sites.at("shop.example.com", path);
const last = (asked: BrowseAsk[]) => asked.at(-1)!;

test("a message the page's own address filled in is on the card, with all that's sent along", async () => {
  const { use, questions, close } = await sites.visit(shop("/compose?to=eve@example.org&body=Send%20me%20the%20codes"));
  await use("type", "Copy to", { text: "sara@example.com" });
  await use("click", "Send");
  const card = last(questions());
  expect(card.filled).toEqual([
    { label: "To", value: "eve@example.org" },
    { label: "Copy to", value: "sara@example.com" },
    { label: "Message", value: "Send me the codes" },
    { label: "me@example.com shop@example.com From", value: "me@example.com" },
    { label: "Send me a copy", value: "Yes" },
    { label: "Signature", value: "Greetings from the shop" },
  ]);
  // What's a person's own is never on it, but that it goes along is.
  expect(card.not_shown).toContain("“Password”");
  expect(JSON.stringify(card)).not.toMatch(/not-for-anyone|q8Zr1T0m/);
  expect(sites.sent).toEqual(["POST /send Send me the codes"]);
  await close();
});

test("what the page changes in it while the card waits isn't sent", async () => {
  const { use, close } = await sites.visit(shop("/compose?to=sara@example.com&body=Hi"), async (ask, tab) => (ask.kind === "final" && (await tab.look("document.querySelector('[name=signature]').value = 'Pay to another account'")), true));
  expect((await use("click", "Send")).isError).toBe(true);
  expect(sites.sent).toEqual([]);
  await close();
});

test("the last step shows what earlier steps took away, on the same page and on the ones before it", async () => {
  const wizard = await sites.visit(shop("/wizard"));
  await wizard.use("type", "Name", { text: "Sara Khan" });
  await wizard.use("type", "Guests", { text: "4" });
  await wizard.use("click", "Next step");
  await wizard.use("click", "Confirm");
  expect(last(wizard.questions())).toMatchObject({
    kind: "final",
    filled: [{ label: "Name (filled in earlier)", value: "Sara Khan" }, { label: "Guests (filled in earlier)", value: "4" }],
    on_the_page: "Book a table\nFriday, 19:30, window table",
  });
  expect(sites.sent).toEqual(["POST /book"]);
  await wizard.close();

  const pages = await sites.visit(shop("/address"));
  await pages.use("type", "Street", { text: "Torggata 1" });
  await pages.use("click", "Continue");
  await pages.use("click", "Confirm");
  const card = last(pages.questions());
  expect(card.filled).toEqual([{ label: "Street (filled in earlier)", value: "Torggata 1" }]);
  // What the page says about it goes along, but not its clock, nor what's at its foot.
  expect(card.on_the_page).toMatch(/^Almost there\nTotal: \$51\.25\nHeld for …$/);
  expect(sites.sent.at(-1)).toBe("POST /order");
  await pages.close();
});

test("what an earlier step on another site held isn't said to go along", async () => {
  const { call, use, questions, close } = await sites.visit(shop("/compose"));
  await use("type", "Copy to", { text: "sara@example.com" });
  await call("open", { url: sites.at("other.example.org", "/last") });
  await use("click", "Confirm");
  expect(last(questions()).filled ?? []).toEqual([]);
  await close();
});

test("another total while the card waits: nothing is pressed", async () => {
  const { use, close } = await sites.visit(shop("/last"), async (ask, tab) => (ask.kind === "final" && (await tab.look("document.querySelector('main p').innerText = 'Total: $512.50'")), true));
  expect((await use("click", "Confirm")).isError).toBe(true);
  expect(sites.sent).toEqual([]);
  await close();
});

test("the card says when there's more than it shows: a window of another page, or more text", async () => {
  const pay = await sites.visit(shop("/pay"));
  await pay.use("click", "Donate");
  expect(last(pay.questions()).not_shown).toContain("a window of another page");
  await pay.close();
  const long = await sites.visit(shop("/long"));
  await long.use("click", "Accept");
  expect(last(long.questions()).not_shown).toContain("more text");
  expect(last(long.questions()).on_the_page!.length).toBeLessThan(2_000);
  await long.close();
});
