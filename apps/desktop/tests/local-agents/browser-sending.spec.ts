import { expect, test } from "@playwright/test";
import { hasOnlyQueries, isConsentService, isCounting, isReading, isSameRequest, methodOf, onlyAsks, sendingOf, throughOf, type PageRequest } from "../../src/local-agents/browser/sending";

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
const lines = (each: PageRequest, typed?: string[]) => sendingOf(each, typed).fields.map(({ label, value, covered }) => `${label}: ${covered ?? value}`);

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
  expect(sendingOf(json({ note: "x y ".repeat(5_000) })).unread).toBe("1 more field than this card can show.");
  expect(sendingOf(json({ a: 1 }, { headers: { "X-Amount": "500" } })).unread).toContain("x-amount");
  expect(lines(json({ session: "a".repeat(64) }))).toEqual(["session: A long code (64 characters)"]);
});

test("passwords, cards and codes are covered whoever filled them in, and what the person typed", () => {
  const card = "4111 1111 1111 1111";
  for (const field of ["password", "userPassword", "otp", "cvv", "refresh_token", "cardNumber", "iban"]) expect(lines(json({ [field]: "test-not-real-1234" })), field).toEqual([expect.stringMatching(/: private$/)]);
  expect(lines(json({ whatever: card, code: "123456", postcode: "10115" }))).toEqual(["whatever: private", "code: private", "postcode: 10115"]);
  expect(lines(json({ answer: "Khan", memo: "Dear Khan, hello", city: "Lahore" }), ["Khan"])).toEqual(["answer: typed", "memo: typed", "city: Lahore"]);
  expect(sendingOf(request(null, "", { url: "https://shop.example.com/of/Khan/x?token=abc&id=4&who=Khan" }), ["Khan"])).toMatchObject({
    address: "https://shop.example.com/of/covered/x",
    fields: [{ label: "token", covered: "private" }, { label: "id", value: "4" }, { label: "who", covered: "typed" }],
  });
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

test("what may go through from now on is shown whole, and never offered for what matters", () => {
  const through = (body: unknown, url = "https://mail.example.com/sync", typed: string[] = []) => {
    const each = json(body, { url });
    return throughOf(each, sendingOf(each, typed), typed);
  };
  expect(through({ op: "read", id: 42 })).toEqual({ method: "POST", path: "/sync", operation: "op: read" });
  expect(through({ day: "2026-12-28", people: 4 }, "https://table.example.com/api/times?type=dinner")).toEqual({ method: "POST", path: "/api/times", operation: "type: dinner" });
  for (const body of [{ op: "send", id: 4 }, { action: "delete_mail" }, { total: 4 }, { price: "4.50" }, { to: "sara" }, { who: "sara@example.com" }, { note: "see you then" }, { token: "x" }]) expect(through(body), JSON.stringify(body)).toBeNull();
  expect(through({ q: "shoes" }, undefined, ["shoes"])).toBeNull();
  expect(through({ id: 4 }, "https://shop.example.com/cart/delete")).toBeNull();
  const unread = request(Buffer.from([8, 1, 200, 255]), "application/x-protobuf");
  expect(throughOf(unread, sendingOf(unread), [])).toBeNull();
});
