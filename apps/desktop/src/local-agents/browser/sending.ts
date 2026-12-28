/*
 * What a page wants to send, read from the request itself (ADR 0064): its method and address, and what's in it, in words
 * a person can read. A press can do anything; this is what it did. What can't be read is said, never left out. Pure.
 */
import { createHash } from "node:crypto";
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
  /** All of it as it is, when `fields` don't add up to it to the last byte: then nobody can agree to it, because nobody saw it all. */
  raw?: string;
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

/** From which page or site it says it is; "" when it doesn't. */
export const saidFrom = (request: PageRequest): string => [headerOf(request, "origin"), headerOf(request, "referer")].find((each) => URL.canParse(each)) ?? "";

/* ---------- Whether two are the same ---------- */

/*
 * To let something go without asking, or to end a no, it has to be exactly the same (`exactOf`, `timelessOf`). Whether two
 * only look alike (`lookOf`) may be guessed to ask or to refuse, never to let go.
 */

/** What a browser puts on any request, and what only names or times this one. */
const ORDINARY = /^(?:accept(?:-.*)?|content-(?:type|length)|user-agent|referer|origin|sec-.*|dnt|cache-control|pragma|priority|upgrade-insecure-requests|cookie|if-.*|range|x-(?:request|correlation|client-request)-id|x-amzn-trace-id|x-datadog-.*|x-b3-.*|traceparent|tracestate|baggage|sentry-trace|newrelic)$/i;

/** The same for two only when nothing in them differs: method, address, headers of the site's own, each value, and files to the last byte. Null: Chrome doesn't have all of it, so it's like no other. */
export const exactOf = (request: PageRequest): string | null => madeOf(request, () => "");
export const isSameRequest = (one: PageRequest, other: PageRequest): boolean => exactOf(one) !== null && exactOf(one) === exactOf(other);

/** The same, but for the time it's sent at: in a field that doesn't say when something is to be, and not one the bot wrote. */
export const timelessOf = (request: PageRequest, wrote: readonly string[] = []): string | null =>
  madeOf(request, (label, value) => (WHEN.test(apart(label.replaceAll(" · ", " "))) || wrote.some((each) => A_TIME.test(each)) ? "" : isNow(value)));

const NOW_MS = 2 * 60_000;
/** A time that something starts, ends or is due at isn't the time it's sent at. */
const WHEN = /(?:^| )(?:start|begin|from|since|end|until|till?|to(?= |$)|due|dates?(?= |$)|day|deadline|expir|schedul|remind|arriv|depart|check|pick|deliver|ship|book|reserv|appoint|slot|when|valid|publish|birth)/i;
/** A page can make any other form of a time or a date that's typed into it. */
const A_TIME = /\d\s?[:.h]\s?\d\d|\d{4}-\d|\d[./]\d{1,2}[./]|\d\s?(?:am|pm|uhr|o'clock)\b|\d{10}/i;
/** How it's written when it's about now; "" when it isn't. */
function isNow(value: string): string {
  const [ms, kind] = /^1\d{9}(?:\.\d+)?$/.test(value) ? [Number(value) * 1_000, "s"] : /^1\d{12}(?:\.\d+)?$/.test(value) ? [Number(value), "ms"] : /^\d{4}-\d\d-\d\d[T ]\d\d:\d\d[\d:.]*(?:Z|[+-]\d\d:?\d\d)?$/i.test(value) ? [Date.parse(value), "date"] : [NaN, ""];
  return Math.abs(ms - Date.now()) <= NOW_MS ? kind : "";
}

/** `leaves`: what stands there for a value that may differ; "" when it may not. */
function madeOf(request: PageRequest, leaves: (label: string, value: string) => string): string | null {
  const body = bodyOf(request);
  if (body === null) return null;
  const type = headerOf(request, "content-type");
  const boundary = boundaryOf(type);
  const text = asText(body);
  const inForm = (all: string) => all.split("&").map((piece) => { const { label, value } = pieceOf(piece); const left = leaves(label, value); return left ? `${label}=<${left}>` : piece; }).join("&");
  const json = text === null || isForm(type, text) ? null : jsonOf(text);
  let said = body;
  if (json) {
    const words = [...json.words];
    for (const { at, path } of leavesOf(json.root)) { const left = leaves(path, valueOf(json.words[at])); if (left) words[at] = `<${left}>`; }
    said = Buffer.from(words.join(" "));
  } else if (text !== null && isForm(type, text)) said = Buffer.from(inForm(text));
  else if (boundary) said = Buffer.from(body.toString("latin1").split(boundary).join("<boundary>"), "latin1"); // each has another
  const [address, asks = ""] = request.url.split("#")[0].split(/\?([\s\S]*)/);
  const headers = Object.entries(request.headers ?? {}).filter(([name]) => !ORDINARY.test(name)).map(([name, value]) => `${name.toLowerCase()}: ${value}`).sort();
  return createHash("sha256").update(JSON.stringify([request.method, address, inForm(asks), headers, boundary ? type.split(";")[0] : type])).update(said).digest("base64");
}

/** What it looks like: where it goes, how its values are called, and the values. */
export interface Look {
  to: string;
  kind: string;
  labels: string[];
  values: string[];
}
export function lookOf(request: PageRequest): Look {
  const { pairs, raw } = pairsOf(request);
  const all = [...askedIn(request.url), ...pairs];
  if (raw) all.push({ label: "", value: createHash("sha256").update(bodyOf(request) ?? "").digest("base64") });
  const [to, labels] = [`${request.method} ${request.url.split(/[?#]/)[0]}`, all.map(({ label }) => label)];
  return { to, kind: JSON.stringify([to, labels]), labels, values: all.map(({ value }) => value) };
}
/** What only reads has a number or a code of its own more often than not, so that nobody keeps the answer. */
export const roughly = ({ kind, values }: Look): string => JSON.stringify([kind, values.map((value) => (isMark(value) ? "" : value))]);
/** What a page wrote down under a name: each value in it but the time, or the name when there's none. */
export function saysIn(name: string, value: string): string[] {
  const all = flat("", value).map((each) => each.value).filter((each) => each !== "" && !isNow(each));
  return all.length > 0 ? all : [name];
}
/** Where they differ; null when they aren't of one kind. */
export const differ = (one: Look, other: Look): number[] | null => (one.kind === other.kind ? one.values.flatMap((value, at) => (value === other.values[at] ? [] : [at])) : null);
/** A number, a time or a yes or no. */
export const isTick = (value: string): boolean => /^(?:-?\d+(?:\.\d+)?|true|false|\d{4}-\d\d-\d\dT[\d:.]+Z?)$/.test(value);
/** One of those, or a code: nothing a person would read. */
export const isMark = (value: string): boolean => isTick(value) || /^(?=.*\d)[\w.-]{6,}$/.test(value);
/** Whether all that says something in the one is in the other as well, sent to the same place. */
export function isWithin(one: Look, other: Look): boolean {
  const pairs = one.values.map((value, at) => ({ value, label: one.labels[at] })).filter(({ value }) => value !== "" && !isNow(value));
  return one.to === other.to && (pairs.length > 0 || one.values.length === 0) && pairs.every(({ value, label }) => other.values.some((each, at) => each === value && (other.labels[at] === label || (value.length > 3 && /\p{L}/u.test(value)))));
}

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
  // With a name in it twice, nobody knows which of the two the site goes by.
  if (json === undefined || saysTwice(jsonOf(body)!.root)) return false;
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
  const { pairs: inBody, unread, raw } = readIn(request);
  const pairs = [...askedIn(request.url), ...inBody];
  // Who gets it, how much, and what it is come first, and stay whole for as long as there's room.
  const [first, rest] = [pairs.filter(({ label }) => comesFirst(label)), pairs.filter(({ label }) => !comesFirst(label))];
  const codes = inPieces(pairs, secrets);
  const all = [...first, ...rest].map((pair) => (codes.has(pair) ? { ...shown(pair.label, "", [], []), covered: "private" as const } : shown(pair.label, pair.value, typed, secrets)));
  const fields = all.slice(0, MAX_FIELDS);
  const shownRaw = raw === undefined ? undefined : shortened(withoutTyped(withoutTyped(withoutAccountNumbers(raw), secrets, "[covered]", 3), typed, THEIRS), Math.min(RAW_BYTES, Math.floor(budget / 3)));
  const isCut = fit(fields, first.length, budget - (shownRaw === undefined ? 0 : bytesOf(shownRaw)));
  const left = all.length - fields.length;
  const also = Object.keys(request.headers ?? {}).filter((name) => /^x-/i.test(name) && [AMOUNT, RECIPIENT].some((words) => words.test(apart(name.slice(2))))).map((name) => name.toLowerCase());
  return {
    method: methodOf(request),
    address: withoutQuestion(request.url, typed, secrets),
    fields,
    unread: [unread, isCut ? "A long text is shortened here." : "", left > 0 ? `${left} more ${left === 1 ? "field" : "fields"} than this card can show.` : "", also.length > 0 ? `It also says something in ${also.slice(0, 8).join(", ")}.` : ""].filter(Boolean).join(" "),
    ...(shownRaw === undefined ? {} : { raw: shownRaw }),
  };
}

interface Pair {
  label: string;
  value: string;
}
/** What's in a body. `raw`: the body itself, when that isn't all of it. */
interface Contents {
  pairs: Pair[];
  unread: string;
  raw?: string;
}
const MORE = "There's more in it than its fields.";

/** Also what stands behind the "?" of its address, when that can't be read. */
function readIn(request: PageRequest): Contents {
  const inBody = pairsOf(request);
  const isWhole = askedIn(request.url).every(({ label, value }) => !(label + value).includes("\ufffd"));
  return isWhole || inBody.raw !== undefined ? inBody : { ...inBody, unread: inBody.unread || MORE, raw: request.url.split(/\?([\s\S]*)/)[1] ?? "" };
}

function pairsOf(request: PageRequest): Contents {
  const body = bodyOf(request);
  if (body === null) return { pairs: [], unread: "The page sends something we can't read.", raw: "" };
  if (body.length === 0) return { pairs: [], unread: "" };
  const type = headerOf(request, "content-type");
  if (/^multipart\/form-data/i.test(type)) return partsOf(body, boundaryOf(type));
  const text = asText(body);
  if (text === null) return { pairs: [], unread: `The page sends ${sizeOf(body.length)} we can't read.`, raw: written(body) };
  if (isForm(type, text)) {
    const pieces = text.split("&").map(pieceOf);
    const isWhole = pieces.every(({ label, value }) => !(label + value).includes("\ufffd"));
    return { pairs: pieces.flatMap(({ label, value }) => flat(label, value)), unread: isWhole ? "" : MORE, ...(isWhole ? {} : { raw: written(body) }) };
  }
  return { pairs: jsonOf(text) ? flat("", text) : [{ label: "Text", value: text }], unread: "" };
}

/** Null when it isn't text, all of it. */
function asText(body: Buffer): string | null {
  const text = body.toString("utf8");
  return /[\u0000-\u0008\u000e-\u001f]/.test(text) || !Buffer.from(text, "utf8").equals(body) ? null : text;
}
/** Bytes as people can look at them: what's no letter by its number. */
const written = (body: Buffer): string => (asText(body) ?? body.toString("latin1").replace(/[^\x20-\x7e\r\n\t]/g, (byte) => `\\x${byte.charCodeAt(0).toString(16).padStart(2, "0")}`)).slice(0, 4 * RAW_BYTES);
const RAW_BYTES = 3_000;

const boundaryOf = (type: string): string => (/^multipart\//i.test(type) ? (/boundary="?([^";]+)/i.exec(type)?.[1] ?? "") : "");
/** Also one sent as it is, by a page that doesn't say what it is. */
const isForm = (type: string, text: string): boolean => /^application\/x-www-form-urlencoded/i.test(type) || (!/^\s*[[{"]/.test(text) && /^[\w.[\]%+-]+=[^\s]*(?:&[\w.[\]%+-]+=[^\s]*)*$/.test(text));
/** "to=eve%40example.org". What it can't decode is a "\ufffd" there. */
function pieceOf(piece: string): Pair {
  const [[label, value] = ["", ""]] = [...new URLSearchParams(piece.replaceAll("&", "%26"))];
  return { label, value };
}
const askedIn = (address: string): Pair[] => (URL.canParse(address) ? [...new URL(address).searchParams].flatMap(([label, value]) => flat(label, value)) : []);

/** Each part of a form with files in it, and whether they make all of it: a browser writes such a form in one way only. */
function partsOf(body: Buffer, boundary: string): Contents {
  const pairs: Pair[] = [];
  const again: string[] = [];
  const parts = boundary ? body.toString("latin1").split(`--${boundary}`).slice(1, -1) : [];
  for (const part of parts) {
    const at = part.indexOf("\r\n\r\n");
    const head = Buffer.from(part.slice(0, at), "latin1").toString("utf8");
    const bytes = Buffer.from(part.slice(at + 4, -2), "latin1");
    const [, label = "", , file, , type] = /^\r\nContent-Disposition: form-data; name="([^"]*)"(; filename="([^"]*)"(\r\nContent-Type: ([\w.+/-]+))?)?$/.exec(head) ?? [];
    if (file !== undefined) pairs.push({ label, value: file || bytes.length > 0 ? `The file “${file}”${type ? ` (${type})` : ""}, ${sizeOf(bytes.length)}` : "No file" });
    else pairs.push(...flat(label, bytes.toString("utf8")));
    const said = `\r\nContent-Disposition: form-data; name="${label}"${file === undefined ? "" : `; filename="${file}"`}${type ? `\r\nContent-Type: ${type}` : ""}\r\n\r\n`;
    again.push(Buffer.from(said, "utf8").toString("latin1") + (file === undefined ? Buffer.from(bytes.toString("utf8"), "utf8") : bytes).toString("latin1"));
  }
  const isWhole = parts.length > 0 && Buffer.from(`${again.map((each) => `--${boundary}${each}\r\n`).join("")}--${boundary}--`, "latin1").equals(body.subarray(0, body.toString("latin1").replace(/\r\n$/, "").length));
  if (isWhole) return { pairs, unread: "" };
  return { pairs, unread: parts.length === 0 ? `The page sends ${sizeOf(body.length)} we can't read.` : MORE, raw: written(body) };
}

/* JSON, word by word: nothing in it is lost, also when a name is there twice, or a number has more digits than one can count with. */

type Node = { at: number } | { list: Node[] } | { named: [string, Node][] };
/** Null when it's no JSON, or only a word or a number. */
function jsonOf(text: string): { words: string[]; root: Node } | null {
  if (parsed(text) === undefined) return null;
  const words = text.match(/[{}[\],:]|"(?:[^"\\]|\\.)*"|[^\s{}[\],:"]+/g)!;
  let at = 0;
  const read = (): Node => {
    const word = words[at++];
    if (word !== "{" && word !== "[") return { at: at - 1 };
    const [list, named]: [Node[], [string, Node][]] = [[], []];
    const end = word === "{" ? "}" : "]";
    while (words[at] !== end) {
      if (words[at] === ",") at++;
      if (word === "[") list.push(read());
      else {
        const name = String(JSON.parse(words[at]));
        at += 2;
        named.push([name, read()]);
      }
    }
    at++;
    return word === "{" ? { named } : { list };
  };
  return { words, root: read() };
}
const valueOf = (word: string): string => (word.startsWith('"') ? (JSON.parse(word) as string) : word);
/** Where each value stands; -1: a list or a group with nothing in it. */
function leavesOf(root: Node, label = ""): { at: number; path: string }[] {
  const walk = (path: string, node: Node): { at: number; path: string }[] => {
    if ("at" in node) return [{ at: node.at, path }];
    if ("list" in node) return node.list.length === 0 ? [{ at: -1, path }] : node.list.flatMap((one, at) => walk(node.list.length === 1 ? path : `${path} ${at + 1}`.trim(), one));
    return node.named.length === 0 && path ? [{ at: -1, path }] : node.named.flatMap(([name, one]) => walk(path ? `${path} · ${name}` : name, one));
  };
  return walk(label, root);
}
const saysTwice = (node: Node): boolean =>
  "named" in node ? new Set(node.named.map(([name]) => name)).size < node.named.length || node.named.some(([, one]) => saysTwice(one)) : "list" in node && node.list.some(saysTwice);

/** Each value in it with its name, also of what's packed into another as text. */
function flat(label: string, value: string, deep = 0): Pair[] {
  const json = deep <= 3 && (/^\s*[[{]/.test(value) || label === "") ? jsonOf(value) : null;
  if (!json) return [{ label, value }];
  return leavesOf(json.root, label).flatMap(({ at, path }) => (at < 0 ? [{ label: path, value: "" }] : json.words[at].startsWith('"') ? flat(path, valueOf(json.words[at]), deep + 1) : [{ label: path, value: json.words[at] }]));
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
  if (bytesOf(text) <= bytes) return text;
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

/** What of it is a code of theirs a digit at a time: in a list, or in fields that are numbered. */
function inPieces(pairs: readonly Pair[], secrets: readonly string[]): Set<Pair> {
  const found = new Set<Pair>();
  const codes = secrets.map((each) => each.replace(/\s/g, "")).filter((each) => each.length > 2);
  const listOf = ({ label }: Pair) => label.replace(/\d+/g, "");
  for (let from = 0, to = 0; codes.length > 0 && from < pairs.length; from = Math.max(to, from + 1)) {
    for (to = from; to < pairs.length && /^.{1,3}$/u.test(pairs[to].value) && listOf(pairs[to]) === listOf(pairs[from]); ) to++;
    const all = pairs.slice(from, to);
    if (all.length > 1 && !matters(all[0].label) && codes.some((code) => all.map(({ value }) => value).join("").includes(code))) for (const each of all) found.add(each);
  }
  return found;
}

function shown(label: string, value: string, typed: readonly string[], secrets: readonly string[]): SentField {
  const read = apart(label) || label || "Text";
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
  if (told.length > 0) for (const [packed, how] of PACKED) left = left.replace(packed, (found) => (holdsOne(unpacked(found, how), told) ? GAP : found));
  return left.replaceAll(new RegExp(`${GAP}+`, "g"), cover);
}

/** What may be base64, with a "/" in it or between two of them, or each letter by its number. */
const PACKED = [[/[\w+/-]{4,}={0,2}/g, "base64"], [/[\w+-]{4,}={0,2}/g, "base64"], [/(?:[\da-f]{2}){3,}/gi, "hex"]] as const;
/** "" when it's no text. */
function unpacked(found: string, how: "base64" | "hex"): string {
  const text = Buffer.from(found, how).toString("utf8");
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
  const between = /^\d{3,}$/.test(typed) ? "[\\s.,·•_/|:-]{0,3}" : "";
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
/** The name a value has itself, without its number in a list. */
const lastOf = (label: string): string => parts(label).at(-1)!;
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
