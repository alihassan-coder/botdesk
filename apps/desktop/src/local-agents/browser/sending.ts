/*
 * What a page wants to send, read from the request itself (ADR 0064): its method and address, and what's in it, in words
 * a person can read. A press can do anything; this is what it did. What can't be read is said, never left out. Pure.
 */
import { siteOf } from "./page";
import { MESSAGE } from "./sockets";
import { addressSoundsFinal, formSoundsFinal, soundsFinal, soundsLikeCode, soundsPrivate, withoutAccountNumbers } from "./words";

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
/** How much of one a card shows: its fields, and how many bytes they are as JSON. */
const MAX_FIELDS = 120;
export const CARD_BYTES = 14_000;
const MAX_LABEL = 200;
/** A long text keeps at least this much, in bytes, before a field is left out. */
const LEAST_BYTES = 160;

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

/** From which page or site it says it is; "" when it doesn't. */
export const saidFrom = (request: PageRequest): string => [headerOf(request, "origin"), headerOf(request, "referer")].find((each) => URL.canParse(each)) ?? "";

/* ---------- Whether two come to the same ---------- */

/** Now, as programs write it. */
const TIME = /^(?:1\d{9}(?:\.\d+)?|1\d{12}(?:\.\d+)?|\d{4}-\d\d-\d\d[T ][\d:.]+(?:Z|[+-][\d:]+)?)$/i;
/** How often something was tried or told, by what it's called. */
const COUNTS_UP = /(?:^| )(?:(?:re)?tr(?:y|ies|ied)|attempts?|seq(?:uence)?|counter|(?:heart ?)?beats?|ticks?|pings?|elapsed|uptime|duration)(?: (?:count(?:er)?|no|nr|num(?:ber)?|ms|s|sec(?:ond)?s?))?$/i;
/** Only a time or a counter: something that a page sends again and again has another each time. */
const ticks = (label: string, value: string): boolean => TIME.test(value) || (/^(?:\d{1,9}(?:\.\d+)?|true|false)$/.test(value) && COUNTS_UP.test(lastOf(label)));
/** That, or a code or a number of its own: a page that tries once more may write another. */
const marks = (label: string, value: string): boolean => ticks(label, value) || /^(?:\d{10,}(?:\.\d+)?|(?=[^\d]*\d)[\w+/=-]{16,}|0\.\d{6,})$/.test(value);
/** Which one it is, how much, or what it's set to: another number there is something else. */
const WHICH = /(?:^| )(?:ids?|uid|pk|key|no|nr|num(?:ber)?|ref(?:erence)?|code|row|item|line|index|pos(?:ition)?|slot|seat|room|table|page|level|status|state|value|option|choice|answer|rating|stars?|size|count|date|day|month|year|hour|minute|time)$/i;
/** That, or any small number that doesn't say what it is. */
const mayCount = (label: string, value: string): boolean => marks(label, value) || (/^\d{1,9}$/.test(value) && label !== "" && !WHICH.test(lastOf(label)) && !matters(label) && !RIGHTS.test(lastOf(label)));

/** The name a value has itself, as words, without its number in a list. */
const lastOf = (label: string): string => parts(label).at(-1)!;

/** What a browser puts on any request, and what only names or times this one. */
const ORDINARY = /^(?:accept(?:-.*)?|content-(?:type|length)|user-agent|referer|origin|sec-.*|dnt|cache-control|pragma|priority|upgrade-insecure-requests|cookie|if-.*|range|x-(?:request|correlation|client-request)-id|x-amzn-trace-id|x-datadog-.*|x-b3-.*|traceparent|tracestate|baggage|sentry-trace|newrelic)$/i;
/** Some sites say in one of these what the request does, and nowhere else. */
const NAMES_IT = /(?:^|[-_])(?:actions?|operation(?:-?name)?|command|method|target)(?:$|[-_])/i;
const headersOf = ({ headers }: PageRequest, which: (name: string) => boolean): string[] => Object.entries(headers ?? {}).filter(([name]) => !ORDINARY.test(name) && which(name)).map(([name, value]) => `${name.toLowerCase()}: ${TIME.test(value) ? "" : value}`).sort();

function comesTo(request: PageRequest, isLeftOut: (label: string, value: string) => boolean, { keepsNames = false } = {}): string {
  const says = headersOf(request, keepsNames ? () => true : (name) => NAMES_IT.test(name));
  const { pairs, unread } = pairsOf(request);
  // To the letter, when it can't be read.
  if (unread || !URL.canParse(request.url)) return JSON.stringify([request.method, request.url, says, request.postDataEntries ?? []]);
  const { origin, pathname, searchParams } = new URL(request.url);
  const all = [...[...searchParams].map(([label, value]) => ({ label, value })), ...pairs];
  const said = all.flatMap(({ label, value }) => (!isLeftOut(label, value) ? [`${label}=${value}`] : keepsNames ? [`${label}=`] : []));
  return JSON.stringify([request.method, origin, pathname, says, said.sort()]);
}

/** What it comes to when a page only tries it once more, under another time, number of its own or count. */
export const thingOf = (request: PageRequest): string => comesTo(request, marks);
/** Wider: also one where a small number differs that doesn't say what it is. Two of these may be two things. */
export const gistOf = (request: PageRequest): string => comesTo(request, mayCount);
/** Narrower: the same method, address and names, and only times and counters differ. What a page says all the time looks so. */
export const beatOf = (request: PageRequest): string => comesTo(request, ticks, { keepsNames: true });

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

const BEATS = /^(?:"?(?:ping|pong|heart_?beat|keep_?alive)"?|primus::p[io]ng::\d+|\{\s*"(?:type|event|op|action|method|cmd)"\s*:\s*"(?:ping|pong|heart_?beat|keep_?alive)"\s*\})$/i;
/** On lines of a known kind, what only means that there. */
const BEATS_ON: [RegExp, RegExp][] = [
  [/^wss?:\/\/[^?#]*\?(?:[^#]*&)?EIO=\d(?:&|$)/i, /^[23]$/],
  [/^wss:\/\/gateway[\w-]*\.discord\.gg\//i, /^\{"op":1,"d":(?:null|\d+)\}$/],
];

/** A message that only keeps an open line open, and nothing else: with one word more in it, it may do something. */
export function isBeating(request: PageRequest): boolean {
  if (request.method !== MESSAGE) return false;
  const said = bodyOf(request)?.toString("utf8").trim() ?? "";
  return BEATS.test(said) || BEATS_ON.some(([line, beat]) => line.test(request.url) && beat.test(said));
}

/* ---------- What's in it, for a person ---------- */

export interface Telling {
  /** What the person typed in the window themself. */
  typed?: readonly string[];
  /** Of that, what they typed as a password, a card or a code. */
  secrets?: readonly string[];
  /** How many bytes there's room for. */
  budget?: number;
}

export function sendingOf(request: PageRequest, { typed = [], secrets = [], budget = CARD_BYTES }: Telling = {}): Sending {
  const { pairs, unread } = pairsOf(request);
  if (URL.canParse(request.url)) pairs.unshift(...[...new URL(request.url).searchParams].flatMap(([label, value]) => flat(label, value)));
  // Who gets it, how much, and what it is come first, and stay whole for as long as there's room.
  const [first, rest] = [pairs.filter(({ label }) => comesFirst(label)), pairs.filter(({ label }) => !comesFirst(label))];
  const all = [...first, ...rest].map(({ label, value }) => shown(label, value, typed, secrets));
  const fields = all.slice(0, MAX_FIELDS);
  const isCut = fit(fields, first.length, budget);
  const left = all.length - fields.length;
  const also = Object.keys(request.headers ?? {}).filter((name) => /^x-/i.test(name) && [AMOUNT, RECIPIENT].some((words) => words.test(apart(name.slice(2))))).map((name) => name.toLowerCase());
  return {
    method: methodOf(request),
    address: withoutQuestion(request.url, typed, secrets),
    fields,
    unread: [unread, isCut ? "A long text is shortened here." : "", left > 0 ? `${left} more ${left === 1 ? "field" : "fields"} than this card can show.` : "", also.length > 0 ? `It also says something in ${also.slice(0, 8).join(", ")}.` : ""].filter(Boolean).join(" "),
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

const bytesOf = (value: unknown): number => Buffer.byteLength(JSON.stringify(value));

/** Shortens long texts in the middle until all fit, those that come first (`first` of them) last. Only then are fields left out, from the end. Whether anything was shortened. */
function fit(fields: SentField[], first: number, budget: number): boolean {
  const room = () => budget - bytesOf(fields);
  let isCut = fields.some(({ label }) => label.includes(NOT_SHOWN));
  const shorten = (from: number, to: number) => {
    const long = fields.slice(from, to).sort((one, other) => bytesOf(one.value) - bytesOf(other.value));
    // Each gets as much as the others; what a short one doesn't need is there for the long ones.
    let left = long.reduce((sum, { value }) => sum + bytesOf(value), 0) + room();
    long.forEach((field, at) => {
      const share = Math.max(Math.floor(left / (long.length - at)), LEAST_BYTES);
      if (bytesOf(field.value) > share) {
        field.value = shortened(field.value, share);
        isCut = true;
      }
      left -= bytesOf(field.value);
    });
  };
  if (room() < 0) shorten(first, fields.length);
  if (room() < 0) shorten(0, first);
  while (room() < 0 && fields.length > 0) fields.pop();
  return isCut;
}

const NOT_SHOWN = "characters not shown]";
/** Its beginning and its end, in this many bytes at most. */
function shortened(text: string, bytes: number): string {
  const letters = [...text];
  const keeping = (count: number) => {
    const end = Math.floor(count / 3);
    return `${letters.slice(0, count - end).join("")} [${(letters.length - count).toLocaleString("en-US")} ${NOT_SHOWN} ${end > 0 ? letters.slice(-end).join("") : ""}`.trimEnd();
  };
  let [least, most] = [0, letters.length];
  while (most - least > 1) {
    const count = Math.floor((least + most) / 2);
    if (bytesOf(keeping(count)) <= bytes) least = count;
    else most = count;
  }
  return keeping(least);
}

const THEIRS = "[typed by the person]";

function shown(label: string, value: string, typed: readonly string[], secrets: readonly string[]): SentField {
  const read = apart(label) || "Text";
  const name = read.length > MAX_LABEL ? shortened(read, MAX_LABEL) : read;
  if (value === "") return { label: name, value };
  const isAll = (words: readonly string[]) => words.some((each) => each.trim() !== "" && each.trim() === value.trim());
  // Nor is how many of something they typed a code, though its field took no more than that.
  if (isAll(secrets) && !(matters(label) && /^\d{1,5}$/.test(value.trim()))) return { label: name, value: "", covered: "private" };
  // In an amount, three digits of a code are a coincidence.
  const left = withoutTyped(withoutAccountNumbers(value), secrets, "[covered]", matters(label) ? 6 : 3);
  // The number of an account has a name of its own, and its last four say which one it is.
  if (/^\[a card or account number ending in \w{4}\]$/.test(left)) return { label: name, value: left };
  if (isPrivateValue(label, value)) return { label: name, value: "", covered: "private" };
  if (matters(label)) return { label: name, value: left };
  if (isAll(typed)) return { label: name, value: "", covered: "typed" };
  const rest = withoutTyped(left, typed, THEIRS);
  // Nobody reads it, and its beginning is enough to tell it from another.
  const isCode = /^[\w+/=.~-]{40,}$/.test(rest) && /\d/.test(rest);
  return { label: name, value: isCode ? `${rest.slice(0, 12)}…${rest.slice(-4)} (a long code, ${rest.length} characters)` : rest };
}

/** For scripts that don't put spaces between words, two letters are a word. */
const UNSPACED = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}\p{Script=Thai}\p{Script=Lao}\p{Script=Khmer}\p{Script=Myanmar}]/u;

/**
 * The text without the words a person typed: also as an address or a page's source writes them, and whatever the case.
 * Words so short that they'd be found anywhere stay, and so do numbers a person counts with.
 */
export function withoutTyped(text: string, typed: readonly string[], cover: string, leastDigits = 5): string {
  const GAP = "\ufdd0"; // no letter of any script
  const told = [...new Set(typed.map((each) => each.trim()))].filter((each) => (/^[\d\s.,]*$/.test(each) ? each.length >= leastDigits : [...each].length > (UNSPACED.test(each) ? 1 : 2)));
  let left = text;
  for (const each of told.sort((one, other) => other.length - one.length)) {
    left = left.replaceAll(each, (found, at: number) => (isWord(each) && (/[\p{L}\p{N}]$/u.test(left.slice(0, at)) || /^[\p{L}\p{N}]/u.test(left.slice(at + found.length))) ? found : GAP));
    if (each.length <= 1_000) left = left.replace(asWritten(each), GAP);
  }
  if (told.length > 0) for (const packed of PACKED) left = left.replace(packed, (found) => (holdsOne(unpacked(found), told) ? GAP : found));
  return left.replaceAll(new RegExp(`${GAP}+`, "g"), cover);
}

/** What may be base64: with a "/" in it, or between two of them. */
const PACKED = [/[\w+/-]{4,}={0,2}/g, /[\w+-]{4,}={0,2}/g];
/** "" when it's no text. */
function unpacked(found: string): string {
  const text = Buffer.from(found, "base64").toString("utf8");
  return /[\ufffd\u0000-\u0008\u000e-\u001f]/.test(text) ? "" : text.toLowerCase();
}
const holdsOne = (text: string, typed: readonly string[]): boolean =>
  text !== "" &&
  typed.some((each) => {
    const at = text.indexOf(each.toLowerCase());
    return at >= 0 && !(isWord(each) && (/[\p{L}\p{N}]$/u.test(text.slice(0, at)) || /^[\p{L}\p{N}]/u.test(text.slice(at + each.length))));
  });

/** Short enough to be a part of other words: then only the whole word is theirs. */
const isWord = (typed: string): boolean => !UNSPACED.test(typed) && ([...typed].length < 6 || /^\d+$/.test(typed));

const IN_HTML: Record<string, string> = { "&": "&amp;|&#38;", "<": "&lt;", ">": "&gt;", '"': "&quot;|&#34;", "'": "&#39;|&#x27;|&apos;" };
/** A pattern for these words in any way an address, a page's source or JSON writes them. */
function asWritten(typed: string): RegExp {
  const hex = (letter: string) => [...Buffer.from(letter, "utf8")].map((byte) => `%(?:25)*${byte.toString(16).padStart(2, "0")}`).join("");
  // A code is often written in groups, or a digit at a time.
  const between = /^\d{4,}$/.test(typed) ? "(?:[\\s-]{0,2})" : "";
  const letters = [...typed.replace(/\s+/g, " ")].map((letter) => {
    if (letter === " ") return "(?:\\s|\\+|%(?:25)*(?:20|0a|0d|09)|&nbsp;)+";
    const ways = [/\w/.test(letter) ? letter : letter.replace(/[\\^$.*+?()[\]{}|/]/g, "\\$&")];
    if (!/[a-z\d]/i.test(letter)) ways.push(hex(letter), ...(IN_HTML[letter] ? [IN_HTML[letter]] : []), [...Array(letter.length)].map((_, at) => `\\\\u${letter.charCodeAt(at).toString(16).padStart(4, "0")}`).join(""));
    return ways.length > 1 ? `(?:${ways.join("|")})` : ways[0];
  });
  const [before, after] = isWord(typed) ? ["(?:(?<![\\p{L}\\p{N}])|(?<=%[0-9a-f]{2}))", "(?![\\p{L}\\p{N}])"] : ["", ""];
  return new RegExp(before + letters.join(between) + after, "giu");
}

const SECRET = /pass(?:word|wd|code|phrase)?$|^pwd$|secret|token|credential|^(?:otp|pin|cvv|cvc|csc|cvn)$|auth[-_]?code|card[-_ ]?(?:number|no)|^pan$|iban/i;
/** Whoever filled it in. */
const isPrivateValue = (label: string, value: string): boolean => {
  const last = label.split(" · ").at(-1) ?? "";
  return value !== "" && (SECRET.test(last) || soundsPrivate(apart(last)) || (/^\d{3,8}$/.test(value) && soundsLikeCode(apart(last))));
};

/** What comes after the "?" is shown as fields. */
function withoutQuestion(address: string, typed: readonly string[], secrets: readonly string[]): string {
  if (!URL.canParse(address)) return address;
  const { origin, pathname } = new URL(address);
  return origin + pathname.split("/").map((part) => {
    const read = unescaped(part);
    return withoutTyped(withoutTyped(withoutAccountNumbers(read), secrets, "", 3), typed, "") === read && !secrets.includes(read) ? part : "covered";
  }).join("/");
}
const unescaped = (part: string): string => {
  try {
    return decodeURIComponent(part);
  } catch {
    return part;
  }
};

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
const RECIPIENT = /(?:^| )(?:to|cc|bcc)$|^from$|recipient|receiver|beneficiary|payee|attendee|guest|e-?mail|phone|mobile|address|account|invite|empf(?:ä|ae)nger|destinat/i;
const THING = /^(?:titles?|subject|betreff|items?|products?|articles?|plan|sku|event|room|service|listing|document|file ?name)(?: (?:name|title))?$/i;

/** The parts of a field's name, without the number it has in a list. */
const parts = (label: string): string[] => label.split(" · ").map((part) => apart(part).replace(/(?: \d+)+$/, ""));
/** It says who gets it, how much, or what it is: a person has to see that whatever else is covered or shortened. */
const matters = (label: string): boolean => {
  const all = parts(label);
  const last = all.at(-1)!;
  return RECIPIENT.test(last) || AMOUNT.test(last) || THING.test(last) || (/^(?:name|label|id)$/i.test(last) && [RECIPIENT, THING].some((words) => words.test(all.at(-2) ?? "")));
};
/** What somebody may do from then on. */
const RIGHTS = /(?:^| )(?:roles?|admin(?:istrator)?s?|owners?|permissions?|scopes?|privileges?|rights|access(?: level)?)$/i;
const comesFirst = (label: string): boolean => matters(label) || RIGHTS.test(lastOf(label)) || /^name$/i.test(lastOf(label));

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
    if (isWords || parts(label).some((part) => AMOUNT.test(part) || RECIPIENT.test(part)) || /[$€£¥₹]|\d[.,]\d{2}$|\S@\S+\.\S|^\+\d{6,}/.test(value)) return null;
  }
  return { method: sending.method, path: pathname, operation: names.sort().join(", ") };
}
