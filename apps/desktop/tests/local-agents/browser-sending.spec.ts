import { expect, test } from "@playwright/test";
import { exactOf, hasOnlyQueries, isBeating, isConsentService, isCounting, isReading, isSameRequest, isWithin, lookOf, methodOf, onlyAsks, sendingOf, throughOf, timelessOf, withoutTyped, type PageRequest } from "../../src/local-agents/browser/sending";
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

const part = (head: string, body: string) => `--XX\r\nContent-Disposition: form-data; ${head}\r\n\r\n${body}\r\n`;
const withFiles = (body: string | Buffer) => request(body, "multipart/form-data; boundary=XX");

test("files by their names", () => {
  const sending = sendingOf(withFiles(`${part('name="to"', "sära")}${part('name="doc"; filename="march.pdf"\r\nContent-Type: application/pdf', "x".repeat(3_000))}${part('name="more"; filename=""', "")}--XX--\r\n`));
  expect(sending.fields.map(({ label, value }) => `${label}: ${value}`)).toEqual(["to: sära", "doc: The file “march.pdf” (application/pdf), 3 KB", "more: No file"]);
  expect([sending.unread, sending.raw]).toEqual(["", undefined]);
});

test("a form that's more than its fields is shown as it is, too: nobody can agree to what the card doesn't show", () => {
  const plain = part('name="note"', "hello");
  const more: Record<string, string | Buffer> = {
    "before it": `pay=500 to eve\r\n${plain}--XX--\r\n`,
    "after it": `${plain}--XX--\r\npay=500 to eve`,
    "in a part's head": `${part('name="note"\r\nX-Pay: 500 to eve', "hello")}--XX--\r\n`,
    "in a part's kind": `${part('name="note"\r\nContent-Type: pay/500-to-eve', "hello")}--XX--\r\n`,
    "in a name twice": `${part('name="note"; name="pay 500 to eve"', "hello")}--XX--\r\n`,
    "with no end": `${plain}--XX\r\npay=500 to eve`,
  };
  for (const [where, body] of Object.entries(more)) {
    const { raw, unread } = sendingOf(withFiles(body));
    expect(raw, where).toMatch(/500.to.eve/);
    expect(unread, where).not.toBe("");
  }
  // What's no text is written by its numbers; a form's address can't say it either.
  expect(sendingOf(withFiles(Buffer.concat([Buffer.from("--XX\r\nContent-Disposition: form-data; name=\"a\"\r\n\r\n"), Buffer.from([255, 65]), Buffer.from("\r\n--XX--\r\n")]))).raw).toContain("\\xffA");
  expect(sendingOf(request("a=%ff&b=1", FORM)).raw).toBe("a=%ff&b=1");
  expect(sendingOf(request(null, "", { method: "GET", url: "https://shop.example.com/go?a=%ff" })).raw).toBe("a=%ff");
  // What the person typed stays covered there.
  expect(sendingOf(withFiles(`4711 Khan\r\n${plain}--XX--\r\n`), { typed: ["Khan"], secrets: ["4711"] }).raw).toMatch(/^\[covered\] \[typed by the person\]/);
});

test("nothing that JSON says is lost: a name that's there twice, a number with more digits than one can count with", () => {
  const twice = request('{"to":"sara","to":"eve","id":12345678901234567891}');
  expect(lines(twice)).toEqual(["to: sara", "to: eve", "id: 12345678901234567891"]);
  expect(onlyAsks(request('{"query":"mutation { x }","query":"{ a }"}'))).toBe(false);
  expect(onlyAsks(request('{"query":"{ a }","variables":{"a":1,"a":2}}'))).toBe(false);
});

test("what can't be read or shown is said", () => {
  expect(sendingOf(request(Buffer.from([8, 1, 200, 255]), "application/x-protobuf"))).toMatchObject({ fields: [], unread: "The page sends 4 bytes we can't read.", raw: "\\x08\\x01\\xc8\\xff" });
  expect(sendingOf({ ...request(null), hasPostData: true, postDataEntries: [{}] })).toMatchObject({ unread: expect.stringContaining("we can't read"), raw: "" }); // a stream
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

test("the same is what's the same to the letter", () => {
  const isSame = (one: PageRequest, other: PageRequest) => isSameRequest(one, other);
  const remove = (more: object, headers: Record<string, string> = {}) => json({ op: "delete", id: 7, ...more }, { headers: { "Content-Type": "application/json", ...headers } });
  expect(isSame(remove({}), remove({}))).toBe(true);
  for (const other of [{ id: 8 }, { op: "keep" }, { tries: 2 }, { on: true }, { at: Date.now() }]) expect(isSame(remove({}), remove(other)), JSON.stringify(other)).toBe(false);
  expect(isSame(remove({ on: true }), remove({ on: false }))).toBe(false);
  expect(isSame(json({ a: 1 }), json({ a: 1 }, { url: "https://shop.example.com/other" }))).toBe(false);
  expect(isSame(json({ a: 1 }), json({ a: 1 }, { url: "https://shop.example.com/api/order?b=1" }))).toBe(false);
  // Some sites say only beside it what it does, and some time each request there.
  expect(isSame(remove({}, { "Next-Action": "aaa" }), remove({}, { "Next-Action": "bbb" }))).toBe(false);
  expect(isSame(remove({}, { "X-Request-Id": "aaa" }), remove({}, { "X-Request-Id": "bbb" }))).toBe(true);
  // A browser writes another mark between the parts of a form each time. A file is the same when all that's in it is.
  const form = (mark: string, file: string) => request(`--${mark}\r\nContent-Disposition: form-data; name="doc"; filename="a.txt"\r\nContent-Type: text/plain\r\n\r\n${file}\r\n--${mark}--\r\n`, `multipart/form-data; boundary=${mark}`);
  expect(isSame(form("AAAA", "pay sara"), form("BBBB", "pay sara"))).toBe(true);
  expect(isSame(form("AAAA", "pay sara"), form("BBBB", "pay evee"))).toBe(false);
  const unread = { ...request(null), hasPostData: true, postDataEntries: [{}] };
  expect(exactOf(unread)).toBeNull(); // nobody can tell
  expect(isSame(unread, unread)).toBe(false);
});

test("only the time it's sent at may differ in what a page repeats", () => {
  const is = (one: object, other: object, wrote: string[] = []) => timelessOf(json(one), wrote) === timelessOf(json(other), wrote);
  const now = Date.now();
  expect(is({ at: now - 60_000 }, { at: now })).toBe(true);
  expect(is({ ts: Math.floor(now / 1_000) - 30 }, { ts: Math.floor(now / 1_000) })).toBe(true);
  expect(is({ sentAt: new Date(now - 30_000).toISOString() }, { sentAt: new Date(now).toISOString() })).toBe(true);
  expect(is({ at: now }, { at: new Date(now).toISOString() })).toBe(false);
  // Not one that isn't about now, nor in a field that says when something is to be, nor one the bot wrote.
  expect(is({ at: now - 180_000 }, { at: now })).toBe(false);
  for (const field of ["start", "startAt", "end_time", "date", "dueAt", "to", "until", "deadline", "scheduledFor", "pickupTime", "checkIn"]) expect(is({ [field]: now - 1_000 }, { [field]: now }), field).toBe(false);
  expect(is({ at: now - 1_000 }, { at: now }, [new Date(now).toISOString()])).toBe(false);
  expect(is({ at: now - 1_000 }, { at: now }, ["10:30 pm"])).toBe(false);
  // No counters, no yes or no, no number that only looks like a time.
  for (const [one, other] of [[{ seq: 1 }, { seq: 2 }], [{ duration: 30 }, { duration: 480 }], [{ on: true }, { on: false }], [{ to: 1234567890, amount: 5 }, { to: 1999999999, amount: 5 }], [{ start: "10:00" }, { start: "23:00" }]]) expect(is(one, other), JSON.stringify(one)).toBe(false);
});

test("“You said no to this” is said only where all of it is in there", () => {
  const isIn = (one: unknown, other: unknown) => isWithin(lookOf(json(one)), lookOf(json(other)));
  expect(isIn(["remove-7"], ["remove-7", "save-note"])).toBe(true);
  expect(isIn({ text: "delete all" }, { text: "delete all", at: Date.now() })).toBe(true);
  expect(isIn({ text: "delete all" }, { text: "delete all now" })).toBe(false);
  expect(isIn({ op: "remove", id: "0b7c1f52" }, { op: "remove", id: "5e2d8a90" })).toBe(false);
  expect(isIn({ id: 7 }, { count: 7 })).toBe(false);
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
  for (const said of ["4 7 1 1", "47-11", "4 . 7 . 1 . 1", "4, 7, 1, 1", "34373131"]) expect(hides(`it is ${said} and more`), said).toBe(`it is ${cover} and more`);
  // A digit at a time, in a list or in fields with numbers.
  const covered = (value: unknown) => sendingOf(json(value), { typed: ["4711"], secrets: ["4711"] }).fields.map((field) => `${field.label}: ${field.covered ?? field.value}`);
  expect(covered({ c: ["4", "7", "1", "1"], n: [4, 7, 1, 1], d1: "4", d2: "7", d3: "1", d4: "1" })).toEqual([...[1, 2, 3, 4].map((at) => `c ${at}: private`), ...[1, 2, 3, 4].map((at) => `n ${at}: private`), ...[1, 2, 3, 4].map((at) => `d${at}: private`)]);
  expect(covered({ sizes: [4, 7, 2] })).toEqual(["sizes 1: 4", "sizes 2: 7", "sizes 3: 2"]);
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
