import { expect, test } from "@playwright/test";
import { fateOf, type Fate, type Moment, type Request } from "../../src/local-agents/browser/steps";
import { addressSoundsFinal, mostPrivateChoice, soundsFinal, soundsLikeConsent } from "../../src/local-agents/browser/words";

/* What becomes of each request a page makes (ADR 0064): the rule itself, without a browser. */

const PAGE = "https://shop.example.com/cart";
const asks = (method: string, url: string, more: Partial<Request> & { body?: string } = {}): Request => {
  const { body = "", ...rest } = more;
  return { request: { method, url: new URL(url, PAGE).href, headers: {}, ...(body ? { hasPostData: true, postDataEntries: [{ bytes: Buffer.from(body).toString("base64") }] } : {}) }, isPage: false, type: "Fetch", page: PAGE, ...rest };
};
const FREE: Moment = { isPersons: false, isFree: true, press: null };
const IDLE: Moment = { ...FREE, isFree: false };
const PRESSED: Moment = { ...IDLE, press: { isFinal: false, isConsent: false } };
const FINAL: Moment = { ...IDLE, press: { isFinal: true, isConsent: false } };
const COOKIES: Moment = { ...IDLE, press: { isFinal: false, isConsent: true } };
const PERSON: Moment = { ...IDLE, isPersons: true };

const cases: [string, Request, [Moment, Fate][]][] = [
  ["what's only read", asks("GET", "/api/items"), [[FREE, "goes"], [IDLE, "goes"], [PRESSED, "goes"], [FINAL, "waits"], [COOKIES, "goes"]]],
  ["a picture", asks("GET", "/pay.png", { type: "Image" }), [[FINAL, "goes"], [PRESSED, "goes"]]],
  ["an address that does something", asks("GET", "/account/delete"), [[PRESSED, "waits"]]],
  ["a POST", asks("POST", "/api/search"), [[FREE, "goes"], [IDLE, "refused"], [PRESSED, "waits"], [FINAL, "waits"], [COOKIES, "quietly"], [PERSON, "goes"]]],
  ["a form", asks("POST", "/order", { isPage: true, type: "Document" }), [[FREE, "quietly"], [IDLE, "refused"], [PRESSED, "waits"]]],
  ["a DELETE", asks("DELETE", "/api/list/42"), [[FREE, "quietly"], [IDLE, "refused"], [PRESSED, "waits"]]],
  ["a POST that says it's a DELETE", asks("POST", "/api/list/42?_method=delete"), [[FREE, "quietly"], [PRESSED, "waits"]]],
  ["the site's own counting", asks("POST", "/api/analytics/collect", { type: "Ping" }), [[IDLE, "quietly"], [PRESSED, "quietly"]]],
  ["a firm that counts", asks("POST", "https://www.google-analytics.com/g/collect"), [[IDLE, "goes"], [PRESSED, "goes"]]],
  ["the same firm's own site", asks("POST", "https://app.posthog.com/api/insight", { page: "https://app.posthog.com/" }), [[PRESSED, "waits"]]],
  ["a firm that keeps cookie choices", asks("POST", "https://consent.cookiebot.com/chosen"), [[COOKIES, "goes"], [PRESSED, "waits"], [IDLE, "refused"]]],
  ["GraphQL that only asks", asks("POST", "/graphql", { body: '{"query":"{ mails { id } }"}' }), [[IDLE, "goes"], [PRESSED, "goes"]]],
  ["GraphQL that names its question only", asks("POST", "/graphql", { body: '{"operationName":"Mails","extensions":{"persistedQuery":{"sha256Hash":"1f"}}}' }), [[PRESSED, "waits"]]],
];
for (const [what, request, fates] of cases)
  test(`${what}: ${[...new Set(fates.map(([, fate]) => fate))].join(", ")}`, () => {
    for (const [moment, fate] of fates) expect(fateOf(request, moment), JSON.stringify(moment)).toBe(fate);
  });

test("getting in and letting someone in are no ordinary presses", () => {
  for (const words of ["Grant access", "Log in", "Sign in with Google", "Continue as Ali", "Register", "Join", "Make public", "Release funds", "Redeem", "Clear all", "Anmelden", "Se connecter", "登录"]) expect(soundsFinal(words), words).toBe(true);
  for (const words of ["Next", "Show more", "Continue", "Filters", "Back"]) expect(soundsFinal(words), words).toBe(false);
  expect(addressSoundsFinal("https://a.example.com/oauth/authorize?app=7")).toBe(true);
});

test("of a cookie notice only a choice that gives nothing away is one; Save and Confirm aren't", () => {
  expect(mostPrivateChoice(["Accept all", "Manage options", "Reject all"])).toBe(2);
  expect(mostPrivateChoice(["Accept all", "Cookie settings"])).toBe(1);
  for (const labels of [["Accept all"], ["Accept all", "Confirm my choices"], ["Save"]]) expect(mostPrivateChoice(labels), labels.join()).toBe(-1);
  for (const label of ["Confirm", "Save my choices", "Delete my data", "Place order"]) expect(soundsLikeConsent(label), label).toBe(false);
});
