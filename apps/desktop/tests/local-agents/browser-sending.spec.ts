import { expect, test } from "@playwright/test";
import { beatOf, gistOf, hasOnlyQueries, isBeating, isConsentService, isCounting, isReading, isSameRequest, methodOf, onlyAsks, sendingOf, thingOf, throughOf, withoutTyped, type PageRequest } from "../../src/local-agents/browser/sending";
import { MESSAGE } from "../../src/local-agents/browser/sockets";

/* What a request holds, in words for a person (ADR 0064). */

const request = (body: string | Buffer | null, type = "application/json", more: Partial<PageRequest> = {}): PageRequest => ({
  url: "https://shop.example.com/api/order",
  method: "POST",
  headers: { "Content-Type": type },
  ...(body === null ? {} : { hasPostData: true, postDataEntries: [{ bytes: Buffer.from(body).toString("base64") }] }),
  ...more,
});
const json = (value: unknown, more: Partial<PageRequest> = {}) => request(JSON.stringify(value), "application/json", more);
const FORM = "application/x-www-form-urlencoded";
const lines = (each: PageRequest, typed: string[] = []) => sendingOf(each, { typed }).fields.map(({ label, value, covered }) => `${label}: ${covered ?? value}`);

test("all that's in it gets a line, by its name", () => {
  expect(lines(request("to=sara%40example.com&deliverTo=12+Oak+St&total=51.25", FORM))).toEqual(["to: sara@example.com", "deliver To: 12 Oak St", "total: 51.25"]);
  expect(lines(json({ items: [{ name: "Tea", quantity: 2 }, { name: "Cup", quantity: 1 }], total: 51.25, gift: false, note: null, tags: [] }))).toEqual(["items 1 · name: Tea", "items 1 · quantity: 2", "items 2 · name: Cup", "items 2 · quantity: 1", "total: 51.25", "gift: false", "note: null", "tags: "]);
  expect(lines(request(`payload=${encodeURIComponent('{"id":1041,"why":"[1,2]"}')}`, FORM))).toEqual(["payload · id: 1041", "payload · why 1: 1", "payload · why 2: 2"]); // packed into another
  expect(lines(request("a=1&b=two", "text/plain"))).toEqual(["a: 1", "b: two"]); // a beacon says nothing of what it is
  expect(lines(request("Hello Sara", "text/plain"))).toEqual(["Text: Hello Sara"]);
  expect(sendingOf(request(null)).fields).toEqual([]);
});

test("files by their names", () => {
  const part = (head: string, body: string) => `--XX\r\nContent-Disposition: form-data; ${head}\r\n\r\n${body}\r\n`;
  const body = `${part('name="to"', "sära")}${part('name="doc"; filename="march.pdf"', "x".repeat(3_000))}${part('name="more"; filename=""', "")}--XX--\r\n`;
  expect(lines(request(body, "multipart/form-data; boundary=XX"))).toEqual(["to: sära", "doc: The file “march.pdf”, 3 KB", "more: No file"]);
});

test("what can't be read or shown is said", () => {
  expect(sendingOf(request(Buffer.from([8, 1, 200, 255]), "application/x-protobuf"))).toMatchObject({ fields: [], unread: "The page sends 4 bytes we can't read." });
  expect(sendingOf({ ...request(null), hasPostData: true, postDataEntries: [{}] }).unread).toContain("we can't read"); // a stream
  const many = sendingOf(json(Object.fromEntries(Array.from({ length: 200 }, (_, at) => [`field${at}`, "x"]))));
  expect([many.fields.length, many.unread]).toEqual([120, "80 more fields than this card can show."]);
  expect(sendingOf(json({ a: 1 }, { headers: { "X-Amount": "500" } })).unread).toContain("x-amount");
  expect(lines(json({ session: "a1b2".repeat(16) }))).toEqual(["session: a1b2a1b2a1b2…a1b2 (a long code, 64 characters)"]);
});

test("a long text is shortened, never what comes after it; who gets it, how much and what it is come first, whole", () => {
  const { fields, unread } = sendingOf(json({ note: `Start ${"x y ".repeat(5_000)} the end`, more: "Hi", to: "eve@example.org", total: 512.5 }));
  expect(fields.map(({ label }) => label)).toEqual(["to", "total", "note", "more"]);
  expect(fields.map(({ value }) => value).filter((value) => value.length < 100)).toEqual(["eve@example.org", "512.5", "Hi"]);
  expect(fields[2].value).toMatch(/^Start x y [\s\S]*\[[\d,]+ characters not shown\][\s\S]* the end$/);
  expect(unread).toBe("A long text is shortened here.");
  // As much as a card takes, in any script, and however many there are.
  const long = { body: "明日の夕方に会いましょう。".repeat(2_000), quoted: '"\n'.repeat(9_000), ...Object.fromEntries(Array.from({ length: 150 }, (_, at) => [`line${at}`, "word ".repeat(100)])) };
  for (const budget of [14_000, 2_000]) expect(Buffer.byteLength(JSON.stringify(sendingOf(json(long), { budget }).fields)), String(budget)).toBeLessThanOrEqual(budget);
});

test("what only looks like a code is shown: a list of recipients, a text without spaces", () => {
  const many = Array.from({ length: 5 }, (_, at) => `person${at}@example.org`).join(",");
  const mail = "明日の夕方六時に駅前のいつもの店で会いましょう。予約は私の名前でしてあります。遅れるときは電話してください。";
  expect(lines(json({ to: many, bcc: many.replaceAll(",", ";"), who: many, body: mail, file: "x" }))).toEqual([`to: ${many}`, `bcc: ${many.replaceAll(",", ";")}`, `who: ${many}`, `body: ${mail}`, "file: x"]);
  expect(lines(json({ recipientId: "a1b2".repeat(16) }))).toEqual([`recipient Id: ${"a1b2".repeat(16)}`]);
});

test("passwords, cards and codes are covered whoever filled them in, and what the person typed", () => {
  const card = "4111 1111 1111 1111";
  for (const field of ["password", "userPassword", "otp", "cvv", "refresh_token", "cardNumber", "iban"]) expect(lines(json({ [field]: "test-not-real-1234" })), field).toEqual([expect.stringMatching(/: private$/)]);
  expect(lines(json({ whatever: card, code: "123456", postcode: "10115" }))).toEqual(["whatever: [a card or account number ending in 1111]", "code: private", "postcode: 10115"]);
  expect(lines(json({ answer: "Khan", memo: "Dear Khan, hello", city: "Lahore" }), ["Khan"])).toEqual(["answer: typed", "memo: Dear [typed by the person], hello", "city: Lahore"]);
  expect(sendingOf(request(null, "", { url: "https://shop.example.com/of/Khan/x?token=abc&id=4&who=Khan" }), { typed: ["Khan"] })).toMatchObject({
    address: "https://shop.example.com/of/covered/x",
    fields: [{ label: "token", covered: "private" }, { label: "id", value: "4" }, { label: "who", covered: "typed" }],
  });
});

test("only the part is covered that has to be: not the mail around an account number, nor a total that has a typed number in it", () => {
  const mail = "Hi Omar,\nplease pay $512.50 to DE89 3704 0044 0532 0130 00 by Friday.";
  expect(lines(json({ to: "omar@example.org", body: mail, beneficiaryIban: "GB82WEST12345698765432" }))).toEqual([
    "to: omar@example.org",
    "beneficiary Iban: [a card or account number ending in 5432]",
    "body: Hi Omar,\nplease pay $512.50 to [a card or account number ending in 3000] by Friday.",
  ]);
  const typed = ["12", "omar@example.org", "Oat", "田中"];
  expect(lines(json({ total: "512.50", quantity: 12, to: "omar@example.org", item: "Oat milk", seat: "12", row: "120", note: "Oats, 私は田中です, omar@example.org" }), typed)).toEqual([
    "total: 512.50", "quantity: 12", "to: omar@example.org", "item: Oat milk", "seat: typed", "row: 120", "note: Oats, 私は[typed by the person]です, [typed by the person]",
  ]);
  // A password isn't shown whatever the page calls it.
  expect(sendingOf(json({ name: "test-not-real-1234", to: "Omar" }), { typed: ["test-not-real-1234"], secrets: ["test-not-real-1234"] }).fields).toEqual([{ label: "name", value: "", covered: "private" }, { label: "to", value: "Omar" }]);
});

test("what they typed is found as an address writes it, too", () => {
  const hides = (text: string) => withoutTyped(text, ["Bright Star", "Zoë & Co", "ab"], "…");
  for (const url of ["https://a.example.com/?q=Bright+Star&x=1", "https://a.example.com/?q=Bright%20Star&x=1", "https://a.example.com/?q=bright%20star&x=1"]) expect(hides(url), url).toBe("https://a.example.com/?q=…&x=1");
  for (const said of ["Zo%C3%AB+%26+Co", "Zo%c3%ab%20%26%20Co", "ZOË & CO", "Zoë &amp; Co"]) expect(hides(`<${said}>`), said).toBe("<…>");
  expect(hides("cab")).toBe("cab");
});

test("only the exact messages that keep a line open", () => {
  const beats = (said: string, url = "wss://shop.example.com/live") => isBeating({ method: MESSAGE, url, hasPostData: true, postDataEntries: [{ bytes: Buffer.from(said).toString("base64") }] });
  for (const said of ["ping", '"pong"', '{"type":"ping"}', '{ "event": "heartbeat" }', "primus::ping::1712"]) expect(beats(said), said).toBe(true);
  for (const said of ['{"type":"ping","order":42}', '{"action":"ping","to":"eve"}', "7", "42", "2", "", "ping eve", '{"op":1,"d":42}', '{"vote":"ping"}', '["ping"]']) expect(beats(said), said).toBe(false);
  expect(beats("2", "wss://shop.example.com/socket.io/?EIO=4&transport=websocket")).toBe(true);
  expect(beats("4", "wss://shop.example.com/socket.io/?EIO=4&transport=websocket")).toBe(false);
  expect(beats('{"op":1,"d":42}', "wss://gateway.discord.gg/?v=10")).toBe(true);
});

test("a method that's dressed up as another", () => {
  expect(methodOf(request("_method=delete&id=4", FORM))).toBe("DELETE");
  expect(methodOf(json({ id: 4, _method: "PATCH" }))).toBe("PATCH");
  expect(methodOf(json({ id: 4 }, { headers: { "X-HTTP-Method-Override": "PUT" } }))).toBe("PUT");
  expect(isReading(request(null, "", { method: "GET", headers: { "x-http-method-override": "DELETE" } }))).toBe(false);
  expect(isReading(request(null, "", { method: "GET", url: "https://shop.example.com/i/4?_method=delete" }))).toBe(false);
  expect(isReading(request(null, "", { method: "GET", url: "https://shop.example.com/pay?method=card" }))).toBe(true);
});

test("GraphQL goes when its document is there and only asks", () => {
  const asks = ["{ me { name } }", "query Mail($id: ID!) { mail(id: $id) { text } }", 'query { a(b: "mutation { x }") }', "# mutation\nquery Q { a }", "fragment F on Mail { id } query Q { mails { ...F } }", "query A { a } query B { b }"];
  for (const query of asks) expect(onlyAsks(json({ query, variables: { id: 1 }, operationName: "Q" })), query).toBe(true);
  const changes = ["mutation { x }", "query A { a } mutation B { b }", "query A { a }mutation{b}", "subscription { x }", "mutation", "", "query A { a", 'query { a(b: "x) }', "fragment F on Mail { id } mutation { x }", "{ a } }"];
  for (const query of changes) expect(onlyAsks(json({ query })), query).toBe(false);
  expect(hasOnlyQueries('query { a(b: """ " mutation { """) }')).toBe(true);
  expect(onlyAsks(json([{ query: "{ a }" }, { query: "mutation { b }" }]))).toBe(false);
  expect(onlyAsks(json({ operationName: "GetMail", extensions: { persistedQuery: { sha256Hash: "ab" } } }))).toBe(false); // only its number
  expect(onlyAsks(json({ query: "{ a }", amount: 5 }))).toBe(false); // that's no GraphQL
  expect(onlyAsks(json({ query: "shoes" }))).toBe(false);
  expect(onlyAsks(json({ query: "{ a }" }, { method: "PUT" }))).toBe(false);
});

test("counting and consent only at the firms that do it for others", () => {
  expect(isCounting("https://www.google-analytics.com/g/collect", "https://shop.example.com/")).toBe(true);
  expect(isCounting("https://shop.example.com/analytics/collect", "https://shop.example.com/")).toBe(false);
  expect(isCounting("https://google-analytics.com.example.org/collect", "https://shop.example.com/")).toBe(false);
  expect(isCounting("https://us.posthog.com/api/projects/1", "https://us.posthog.com/project/1")).toBe(false); // someone works there
  expect(isConsentService("https://privacyportal.onetrust.com/request/v1/consentreceipts", "https://shop.example.com/")).toBe(true);
  expect(isConsentService("https://cookies.example.com/api/checkout", "https://cookies.example.com/")).toBe(false);
});

test("the same request again, and one that isn't", () => {
  expect(isSameRequest(json({ a: 1 }), json({ a: 1 }))).toBe(true);
  expect(isSameRequest(json({ a: 1 }), json({ a: 2 }))).toBe(false);
  expect(isSameRequest(json({ a: 1 }), json({ a: 1 }, { url: "https://shop.example.com/other" }))).toBe(false);
  const unread = { ...request(null), hasPostData: true, postDataEntries: [{}] };
  expect(isSameRequest(unread, unread)).toBe(false); // nobody can tell
});

test("the same thing once more, something nearly the same, and what a page says all the time", () => {
  const is = (one: PageRequest, other: PageRequest) => [thingOf, gistOf, beatOf].map((of) => of(one) === of(other));
  const remove = (more: object, headers: Record<string, string> = {}) => json({ op: "delete", id: 7, ...more }, { headers: { "Content-Type": "application/json", ...headers } });
  // [the same thing, nearly the same, what it says all the time]
  expect(is(remove({ tries: 1, at: 1_790_000_000_000 }), remove({ tries: 2, at: 1_790_000_009_000 }))).toEqual([true, true, true]);
  expect(is(remove({}), remove({ retryCount: 2 }))).toEqual([true, true, false]);
  expect(is(remove({ key: "9f1c2b3a4d5e6f70" }), remove({ key: "0a1b2c3d4e5f6071" }))).toEqual([true, true, false]);
  expect(is(remove({ k: 1 }), remove({ k: 2 }))).toEqual([false, true, false]);
  for (const other of [{ id: 8 }, { op: "keep" }, { amount: 5 }, { role: 2 }, { invoiceId: 3 }, { on: true }]) expect(is(remove({}), remove(other)), JSON.stringify(other)).toEqual([false, false, false]);
  // Some sites say only beside it what it does, and some time each request there.
  expect(is(remove({}, { "Next-Action": "aaa" }), remove({}, { "Next-Action": "bbb" }))).toEqual([false, false, false]);
  expect(is(remove({}, { "X-Request-Id": "aaa" }), remove({}, { "X-Request-Id": "bbb" }))).toEqual([true, true, true]);
  expect(is(remove({}, { "X-Mode": "a" }), remove({}, { "X-Mode": "b" }))).toEqual([true, true, false]);
  const packed = (byte: number) => request(Buffer.from([8, byte, 200, 255]), "application/x-protobuf");
  expect(is(packed(1), packed(2))).toEqual([false, false, false]);
  expect(is(packed(1), packed(1))).toEqual([true, true, true]);
});

test("among very many fields, what somebody may do from then on comes before the rest", () => {
  const { fields } = sendingOf(json({ ...Object.fromEntries(Array.from({ length: 200 }, (_, at) => [`field${at}`, "x"])), member_role: "x", isAdmin: true, owner: "eve", permissions: ["all"], scope: "write" }));
  expect(fields.slice(0, 5).map(({ label }) => label)).toEqual(["member role", "is Admin", "owner", "permissions", "scope"]);
});

test("a code is found when the page packed it, or put spaces into it; a word that only looks packed stays", () => {
  const cover = "[x]";
  const hides = (text: string) => withoutTyped(text, ["4711", "Bright Star"], cover, 3);
  for (const packed of ["NDcxMQ==", "NDcxMQ", Buffer.from("user:4711").toString("base64"), Buffer.from("Bright Star").toString("base64url")]) expect(hides(`it is ${packed}, so`), packed).toBe(`it is ${cover}, so`);
  expect(hides("https://a.example/x/NDcxMQ/y")).toBe(`https://a.example/x/${cover}/y`);
  expect(hides("4 7 1 1 and 47-11")).toBe(`${cover} and ${cover}`);
  expect(hides("Dinner at eight, table 14711")).toBe("Dinner at eight, table 14711");
});

test("what may go through from now on is shown whole, and never offered for what matters", () => {
  const through = (body: unknown, url = "https://mail.example.com/sync", typed: string[] = []) => {
    const each = json(body, { url });
    return throughOf(each, sendingOf(each, { typed }), typed);
  };
  expect(through({ op: "read", id: 42 })).toEqual({ method: "POST", path: "/sync", operation: "op: read" });
  expect(through({ day: "2026-12-28", people: 4 }, "https://table.example.com/api/times?type=dinner")).toEqual({ method: "POST", path: "/api/times", operation: "type: dinner" });
  for (const body of [{ op: "send", id: 4 }, { action: "delete_mail" }, { total: 4 }, { price: "4.50" }, { to: "sara" }, { who: "sara@example.com" }, { recipients: [{ id: 4 }] }, { note: "see you then" }, { token: "x" }]) expect(through(body), JSON.stringify(body)).toBeNull();
  expect(through({ q: "shoes" }, undefined, ["shoes"])).toBeNull();
  expect(through({ id: 4 }, "https://shop.example.com/cart/delete")).toBeNull();
  const unread = request(Buffer.from([8, 1, 200, 255]), "application/x-protobuf");
  expect(throughOf(unread, sendingOf(unread), [])).toBeNull();
});
