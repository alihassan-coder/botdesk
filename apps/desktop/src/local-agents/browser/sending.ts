/*
 * What a page wants to send, read from the request itself (ADR 0064): its method and address, and what's in it, in words
 * a person can read. A press can do anything; this is what it did. What can't be read is said, never left out. Pure.
 */
import { siteOf } from "./page";
import { MESSAGE } from "./sockets";
import { addressSoundsFinal, formSoundsFinal, holdsAccountNumber, soundsFinal, soundsLikeCode, soundsPrivate } from "./words";

/** A request as Chrome tells of it, before it leaves. */
export interface PageRequest {
  url: string;
  method: string;
  headers?: Record<string, string>;
  hasPostData?: boolean;
  /** The body in pieces, in base64. A piece without any is a file on the disk, or a stream. */
  postDataEntries?: { bytes?: string }[];
}

export interface SentField {
  label: string;
  value: string;
  /** It isn't shown: a password, a card or a code, or what the person typed in the window themself. */
  covered?: "private" | "typed";
}

export interface Sending {
  /** What it counts as: "DELETE" also when it's dressed up as a POST. */
  method: string;
  address: string;
  fields: SentField[];
  /** What it holds that a card can't show, in BotDesk's words; "" when everything is in `fields`. */
  unread: string;
}

const READING = /^(?:GET|HEAD|OPTIONS)$/;
const METHOD = /^(?:GET|HEAD|OPTIONS|POST|PUT|PATCH|DELETE)$/;
/** How much of one a card shows. */
const MAX_FIELDS = 120;
const MAX_CHARS = 12_000;

const headerOf = ({ headers }: PageRequest, name: string): string => Object.entries(headers ?? {}).find(([each]) => each.toLowerCase() === name)?.[1] ?? "";

/** The body as bytes; null when Chrome has only a part of it. */
function bodyOf({ hasPostData, postDataEntries = [] }: PageRequest): Buffer | null {
  if (!hasPostData) return Buffer.alloc(0);
  if (postDataEntries.length === 0 || postDataEntries.some(({ bytes }) => bytes === undefined)) return null;
  return Buffer.concat(postDataEntries.map(({ bytes }) => Buffer.from(bytes!, "base64")));
}

/** The method it counts as. Some sites send all as POST and say in it what they mean. */
export function methodOf(request: PageRequest): string {
  const said = ["x-http-method-override", "x-http-method", "x-method-override"].map((name) => headerOf(request, name));
  const inAddress = URL.canParse(request.url) ? [...new URL(request.url).searchParams] : [];
  const inBody = READING.test(request.method) ? [] : pairsOf(request).pairs;
  const named = [...inAddress, ...inBody.map(({ label, value }): [string, string] => [label, value])].filter(([name]) => /^_?(?:http_?)?method$/i.test(name)).map(([, value]) => value);
  return [...said, ...named].map((each) => each.trim().toUpperCase()).find((each) => METHOD.test(each) && !READING.test(each)) ?? request.method.toUpperCase();
}
export const isReading = (request: PageRequest): boolean => READING.test(methodOf(request));
/** It says that it's something else than it looks. */
export const isDisguised = (request: PageRequest): boolean => methodOf(request) !== request.method.toUpperCase();

/** Two that are the same to the site: sent again, one stands for the other. */
export const isSameRequest = (one: PageRequest, other: PageRequest): boolean => one.method === other.method && one.url === other.url && bodyOf(one) !== null && bodyOf(other)?.equals(bodyOf(one)!) === true;

/* ---------- What goes without asking ---------- */

const hosts = (list: string): ((url: string, page: string) => boolean) => {
  const all = list.split(" ");
  const within = (host: string) => all.find((each) => host === each || host.endsWith(`.${each}`));
  // On such a firm's own site it isn't counting: there someone works with it.
  return (url, page) => URL.canParse(url) && within(new URL(url).hostname) !== undefined && !(URL.canParse(page) && within(new URL(page).hostname) === within(new URL(url).hostname));
};
/** Firms that count visitors, measure pages and sell their places for ads. */
export const isCounting = hosts(
  "google-analytics.com analytics.google.com googletagmanager.com doubleclick.net googleadservices.com googlesyndication.com segment.io api.segment.com mixpanel.com amplitude.com hotjar.com hotjar.io clarity.ms browser-intake-datadoghq.com " +
    "browser-intake-datadoghq.eu nr-data.net sentry.io bugsnag.com posthog.com plausible.io matomo.cloud fullstory.com heapanalytics.com optimizely.com criteo.com criteo.net adnxs.com rubiconproject.com pubmatic.com taboola.com outbrain.com " +
    "scorecardresearch.com quantserve.com chartbeat.net cloudflareinsights.com bat.bing.com px.ads.linkedin.com analytics.tiktok.com tr.snapchat.com ct.pinterest.com mc.yandex.ru omtrdc.net demdex.net mparticle.com logrocket.io lr-ingest.io",
);
/** Firms that keep what was chosen in a cookie notice, for other sites. */
export const isConsentService = hosts(
  "onetrust.com onetrust.io cookielaw.org cookiebot.com usercentrics.eu usercentrics.com didomi.io privacy-center.org trustarc.com truste.com consensu.org privacy-mgmt.com sp-prod.net iubenda.com termly.io osano.com axept.io axeptio.eu " +
    "fundingchoicesmessages.google.com cookiehub.net cookieyes.com cookie-script.com civiccomputing.com",
);

/** GraphQL sends its questions as POST too, and says in them whether they change anything. */
export function onlyAsks(request: PageRequest): boolean {
  if (request.method !== "POST" || isDisguised(request)) return false;
  const body = bodyOf(request)?.toString("utf8") ?? "";
  if (/^application\/graphql\b/i.test(headerOf(request, "content-type"))) return hasOnlyQueries(body);
  const json = parsed(body);
  const asked = Array.isArray(json) ? json : [json];
  return asked.length > 0 && asked.every((each) => isObject(each) && typeof each.query === "string" && Object.keys(each).every((key) => ["query", "operationName", "variables", "extensions"].includes(key)) && hasOnlyQueries(each.query));
}

/** Whether each part of a GraphQL document is a query, or a fragment of one. */
export function hasOnlyQueries(document: string): boolean {
  const bare = document.replace(/"""(?:\\"""|[\s\S])*?"""|"(?:\\.|[^"\\\n])*"|#[^\n]*/g, " ");
  if (bare.includes('"')) return false;
  const kinds: string[] = [];
  let depth = 0;
  let isNew = true;
  for (const [token] of bare.matchAll(/[{}()[\]]|[_A-Za-z]\w*/g)) {
    if (isNew) kinds.push(token);
    isNew = false;
    if ("{([".includes(token)) depth++;
    if ("})]".includes(token)) depth--;
    if (depth < 0) return false;
    if (depth === 0 && token === "}") isNew = true;
  }
  return depth === 0 && isNew && kinds.length > 0 && kinds.every((kind) => ["{", "query", "fragment"].includes(kind));
}

/** A message that only keeps an open line open: "ping", or a number. */
export function isBeating(request: PageRequest): boolean {
  const said = request.method === MESSAGE ? bodyOf(request)!.toString("utf8").trim() : "x";
  return said.length < 100 && /^(?:\d{0,2}|"?(?:ping|pong|heart_?beat|keep_?alive|primus::p[io]ng::\d+)"?|\{"(?:type|event|op|action|method|cmd)":"(?:ping|pong|heart_?beat|keep_?alive)"[^{}]*\}|\{"op":1,"d":(?:null|\d+)\})$/i.test(said);
}

/* ---------- What's in it, for a person ---------- */

/** `typed`: what the person typed in the window themself. */
export function sendingOf(request: PageRequest, typed: readonly string[] = []): Sending {
  const { pairs, unread } = pairsOf(request);
  if (URL.canParse(request.url)) pairs.unshift(...[...new URL(request.url).searchParams].flatMap(([label, value]) => flat(label, value)));
  const fields: SentField[] = [];
  let size = 0;
  let left = 0;
  for (const { label, value } of pairs) {
    const field = shown(label, value, typed);
    size += field.label.length + field.value.length;
    if (fields.length < MAX_FIELDS && size <= MAX_CHARS) fields.push(field);
    else left++;
  }
  const also = Object.keys(request.headers ?? {}).filter((name) => /^x-/i.test(name) && [AMOUNT, RECIPIENT].some((words) => words.test(apart(name.slice(2))))).map((name) => name.toLowerCase());
  return {
    method: methodOf(request),
    address: withoutQuestion(request.url, typed),
    fields,
    unread: [unread, left > 0 ? `${left} more ${left === 1 ? "field" : "fields"} than this card can show.` : "", also.length > 0 ? `It also says something in ${also.slice(0, 8).join(", ")}.` : ""].filter(Boolean).join(" "),
  };
}

interface Pair {
  label: string;
  value: string;
}

function pairsOf(request: PageRequest): { pairs: Pair[]; unread: string } {
  const body = bodyOf(request);
  if (body === null) return { pairs: [], unread: "The page sends something we can't read." };
  if (body.length === 0) return { pairs: [], unread: "" };
  const type = headerOf(request, "content-type");
  if (/^multipart\/form-data/i.test(type)) return partsOf(body, /boundary="?([^";]+)/i.exec(type)?.[1] ?? "");
  const text = body.toString("utf8");
  if (/^application\/x-www-form-urlencoded/i.test(type)) return { pairs: [...new URLSearchParams(text)].flatMap(([label, value]) => flat(label, value)), unread: "" };
  if (parsed(text) !== undefined) return { pairs: flat("", text), unread: "" };
  // Sent as it is, by a page that doesn't say what it is.
  if (/^[\w.[\]%+-]+=[^\s]*(?:&[\w.[\]%+-]+=[^\s]*)*$/.test(text)) return { pairs: [...new URLSearchParams(text)].flatMap(([label, value]) => flat(label, value)), unread: "" };
  if (!text.includes("\ufffd") && !/[\u0000-\u0008\u000e-\u001f]/.test(text)) return { pairs: [{ label: "Text", value: text }], unread: "" };
  return { pairs: [], unread: `The page sends ${sizeOf(body.length)} we can't read.` };
}

function partsOf(body: Buffer, boundary: string): { pairs: Pair[]; unread: string } {
  const pairs: Pair[] = [];
  const parts = boundary ? body.toString("latin1").split(`--${boundary}`).slice(1, -1) : [];
  for (const part of parts) {
    const at = part.indexOf("\r\n\r\n");
    const head = Buffer.from(part.slice(0, at), "latin1").toString("utf8");
    const bytes = Buffer.from(part.slice(at + 4, -2), "latin1");
    const label = /\bname="([^"]*)"/i.exec(head)?.[1] ?? "";
    const file = /\bfilename="([^"]*)"/i.exec(head)?.[1];
    if (file !== undefined) pairs.push({ label, value: file ? `The file “${file}”, ${sizeOf(bytes.length)}` : "No file" });
    else pairs.push(...flat(label, bytes.toString("utf8")));
  }
  return { pairs, unread: parts.length === 0 ? `The page sends ${sizeOf(body.length)} we can't read.` : "" };
}

/** Each value in it with its name, also of what's packed into another as text. */
function flat(label: string, value: string, deep = 0): Pair[] {
  const json = /^\s*[[{]/.test(value) || label === "" ? parsed(value) : undefined;
  if (json === undefined || deep > 3) return [{ label, value }];
  const found: Pair[] = [];
  const walk = (path: string, each: unknown) => {
    if (Array.isArray(each)) return each.length === 0 ? void found.push({ label: path, value: "" }) : each.forEach((one, at) => walk(each.length === 1 ? path : `${path} ${at + 1}`.trim(), one));
    if (isObject(each)) return Object.entries(each).forEach(([key, one]) => walk(path ? `${path} · ${key}` : key, one));
    if (typeof each === "string") return void found.push(...flat(path, each, deep + 1));
    found.push({ label: path, value: String(each) });
  };
  walk(label, json);
  return found;
}

function shown(label: string, value: string, typed: readonly string[]): SentField {
  const name = apart(label) || "Text";
  if (isPrivateValue(label, value)) return { label: name, value: "", covered: "private" };
  if (typed.some((each) => each.trim().length > 1 && value.includes(each.trim()))) return { label: name, value: "", covered: "typed" };
  return { label: name, value: /^\S{40,}$/.test(value) && !/^https?:/.test(value) ? `A long code (${value.length} characters)` : value };
}

const SECRET = /pass(?:word|wd|code|phrase)?$|^pwd$|secret|token|credential|^(?:otp|pin|cvv|cvc|csc|cvn)$|auth[-_]?code|card[-_ ]?(?:number|no)|^pan$|iban/i;
/** Whoever filled it in. */
const isPrivateValue = (label: string, value: string): boolean => {
  const last = label.split(" · ").at(-1) ?? "";
  return value !== "" && (SECRET.test(last) || soundsPrivate(apart(last)) || holdsAccountNumber(value) || (/^\d{3,8}$/.test(value) && soundsLikeCode(apart(last))));
};

/** What comes after the "?" is shown as fields. */
function withoutQuestion(address: string, typed: readonly string[]): string {
  if (!URL.canParse(address)) return address;
  const { origin, pathname } = new URL(address);
  return origin + pathname.split("/").map((part) => (part && shown("", part.replaceAll("%20", " "), typed).covered ? "covered" : part)).join("/");
}

/** "cardNumber" and "card_number" as words. */
const apart = (name: string): string => name.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_-]+/g, " ").replace(/\[(\w*)\]/g, " $1").replace(/\s+/g, " ").trim();
const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const parsed = (text: string): unknown => {
  try {
    const json: unknown = JSON.parse(text);
    return typeof json === "object" && json !== null ? json : undefined;
  } catch {
    return undefined;
  }
};
const sizeOf = (bytes: number): string => (bytes < 1_024 ? `${bytes} bytes` : bytes < 1_048_576 ? `${Math.round(bytes / 1_024)} KB` : `${(bytes / 1_048_576).toFixed(1)} MB`);

/* ---------- Letting an address through from now on ---------- */

/** What a rule of a person covers on one site: a method, a path, and the operation when the request names one. */
export interface Through {
  method: string;
  path: string;
  /** "op: read"; "" when it names none. */
  operation: string;
}

const OPERATION = /^(?:op|operation|operation ?name|action|method|cmd|command|type|fn|func|function|event|task|verb|mode)$/i;
const AMOUNT = /amount|total|price|\bsum\b|cost|fee|balance|currency|betrag|preis|montant|prix|importe|precio|preço|kwota|tutar|quantity|\bqty\b/i;
const RECIPIENT = /^(?:to|cc|bcc|from)$|recipient|e-?mail|phone|mobile|address|account|invite|empf(?:ä|ae)nger|destinat/i;

/**
 * What "always let this address through" would cover. Null when it isn't offered: the press or the address has a final
 * word, something can't be read, or there's an amount, a recipient or words of the bot's in it.
 */
export function throughOf(request: PageRequest, sending: Sending, typed: readonly string[]): Through | null {
  const { pathname } = new URL(request.url);
  if (sending.unread || !siteOf(request.url) || addressSoundsFinal(request.url) || formSoundsFinal(request.url) || sending.fields.some(({ covered }) => covered)) return null;
  const names: string[] = [];
  for (const { label, value } of sending.fields) {
    const last = label.split(" · ").at(-1)!;
    if (OPERATION.test(last) && /^[A-Za-z][\w.:/-]{0,60}$/.test(value)) {
      if (soundsFinal(apart(value.replace(/[.:/]/g, " "))) || soundsFinal(value)) return null;
      names.push(`${last}: ${value}`);
      continue;
    }
    const isWords = /\p{L}\S*\s+\S*\p{L}/u.test(value) || typed.some((each) => each.trim().length > 1 && value.includes(each.trim()));
    if (isWords || AMOUNT.test(last) || RECIPIENT.test(last) || /[$€£¥₹]|\d[.,]\d{2}$|\S@\S+\.\S|^\+\d{6,}/.test(value)) return null;
  }
  return { method: sending.method, path: pathname, operation: names.sort().join(", ") };
}
