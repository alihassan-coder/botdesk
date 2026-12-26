/*
 * What an agent sees of a page in the bots' browser (ADR 0058), as the server's own browser shows one
 * (`apps/api/src/browser/page.py`): its address, title, visible text, and a numbered list of what can be clicked or
 * typed into. Pure: the scripts that look are in `scripts.ts`.
 */
import { isDeepStrictEqual } from "node:util";
import { formSoundsFinal, holdsAccountNumber, soundsFinal, soundsLikeCard, soundsLikeCode, soundsLikeExpiry, soundsPrivate } from "./words";

export const MAX_ELEMENTS = 150;
export const TEXT_CHARS = 8_000;

export interface PageElement {
  ref: number;
  tag: string;
  name: string;
  /** All that's written on it: its label, its text, its title. A label for screen readers can say less than the button does. */
  words: string;
  type: string;
  role: string;
  href: string;
  /** The form it's in, as it would be sent from here: by this button, or by Enter. Null outside a form. */
  form: PageForm | null;
  /** Pressing it sends its form. */
  submits: boolean;
  /** The page says it's for searching: a search box, or in a search form. */
  searches: boolean;
  /** What else a field is called: its example text, its names in the page; for a short one that takes digits, the words beside it. */
  hints: string;
  /** A short field that takes digits, as for a code. */
  digits: boolean;
  /** What the browser would fill in here: "cc-number", "one-time-code", "new-password"… */
  autocomplete: string;
  /** Text on the page itself that can be written in, like the box of a chat. */
  editable: boolean;
}

export interface PageForm {
  /** "get" or "post"; "" when the page doesn't say, like most apps whose scripts do the sending. */
  method: string;
  /** The address it goes to: of one that's sent as an address, with what's hidden in it. */
  to: string;
  /** What's written on the button that sends it. */
  button: string;
}

/** An element as it stands in the list a bot reads. */
export interface Listed extends PageElement {
  /** The words of its row, when another on the page reads the same; else "". */
  around: string;
}

export interface PageView {
  url: string;
  title: string;
  text: string;
  elements: Listed[];
  /** What happened meanwhile that the page itself doesn't show: a question it asked, a file it saved. */
  notes?: string[];
}

/** One document at one address: what a person agrees to is agreed for this, and for no other page. */
export interface Place {
  /** The browser's own mark for the document, a new one with every page that's loaded. */
  document: string;
  address: string;
}

/** An element, looked at closely, with a point on it to press. */
export interface Found {
  element: PageElement;
  place: Place;
  x: number;
  y: number;
  /** What's in the way, when there's nowhere to press it. */
  blocked: "" | "covered" | "frame" | "inner";
  /** It stands on a page about paying: any button there may be the one that pays. */
  paying: boolean;
  /** All that goes along with it, whoever filled it in, but for what's a person's own: in its form, its dialog or on the page. */
  filled: Filled[];
  /** What the bot filled in before on this site, that isn't on the page any more. */
  earlier: { label: string; value: string }[];
  /** What goes along that a card can't show. */
  notShown: string[];
  /** Of a dropdown: what it offers, the first of it. */
  options: string[] | null;
  /** Of a tick box: whether it's ticked. */
  ticked: boolean | null;
  /** The box over the page that it's in: a dialog, or a menu. */
  popup: Popup | null;
  /** What's on the buttons next to it. */
  beside: string[];
  /** What the bot pressed before that box came up. */
  opener: { said: string; words: string } | null;
  /** Using it sends something at once: the page says so, or it was seen before. */
  sendsAtOnce: boolean;
  /** What the page asked when this was pressed before, and got a no to; else "". */
  asks: string;
  /** What's written around it, in its row, card or dialog: a piece for each cell or block. */
  row: string[];
  /** The heading above it. */
  heading: string;
  /** It's one of several: others on the page read the same, or it stands in a row. */
  isListed: boolean;
  /** How many there are, this one included, that read the same and have the same around them, and the how manieth it is. */
  alike: { count: number; nth: number };
  /** Short forms of all that it is, and of what goes along with it: when they change, so does what would be done. */
  about: string;
  along: string;
}

export interface Popup {
  text: string;
  /** What's on its other buttons. */
  buttons: string[];
  isDialog: boolean;
  /** It's for picking a day, a time or one of a list. */
  isPicker: boolean;
}

/** A notice about cookies that's over the page. */
export interface Notice {
  words: string;
  buttons: { ref: number; label: string }[];
  /** Something in it is ticked already that needn't be. */
  ticked: boolean;
}

/** What `inspect` answered, as far as the page can tell. */
export type Inspected = Omit<Found, "place" | "earlier" | "notShown" | "opener" | "asks"> & {
  names: string;
  /** Parts of the page that go along and can't be read: a window of another page, or what a page keeps to itself. */
  closed: { frame: boolean; part: boolean };
  /** The fields the bot filled in that are still on the page. */
  there: { mark: number; isEmpty: boolean }[];
};
/** With what's known here: which words are about a card, and what's never shown. */
export function understood({ names, closed, there: _, ...found }: Inspected, place: Place): Found {
  const paying = found.paying || soundsLikeCard(names);
  const isOwn = ({ element, value }: Filled) => isPrivate(element) || (paying && isField(element) && soundsLikeExpiry(`${element.name} · ${element.hints}`)) || holdsAccountNumber(value);
  const [own, filled] = [found.filled.filter(isOwn), found.filled.filter((each) => !isOwn(each) && each.value !== "")];
  const notShown = [...own.map(({ label }) => `what's in “${label}”`), ...(closed.frame ? ["a window of another page on it"] : []), ...(closed.part ? ["a part of the page that can't be read"] : [])];
  return { ...found, place, paying, filled, notShown, earlier: [], opener: null, asks: "" };
}

/** What a page says about a final step. A number that goes on by itself, like a clock's, is "…" in it. */
export interface Around {
  words: string[];
  /** There's more than fits. */
  more: boolean;
}
/** A piece of text without its numbers. (The page's scripts use it as it's written here.) */
export function ticking(text: string): string {
  return text.replace(/\d(?:[\d:.,]*\d)?/g, "…");
}
export const isSameAround = (then: Around, now: Around | null): boolean => now !== null && then.more === now.more && then.words.length === now.words.length && then.words.every((words, at) => words === now.words[at] || words === ticking(now.words[at]));

/**
 * Whether this is what was looked at before, and nothing about it is different: a person agreed to just that. Outside a
 * row or a dialog, a number beside it may go on. `around`: what the page says was compared already.
 */
export function isSame(one: Found, other: Found, around = false): boolean {
  const rowOf = ({ row, isListed }: Found) => (around ? null : isListed ? row : row.map(ticking));
  return samePlace(one.place, other.place) && one.about === other.about && one.along === other.along && isDeepStrictEqual([rowOf(one), one.heading, one.alike], [rowOf(other), other.heading, other.alike]);
}

/** A field, with what's in it now. */
export interface Filled {
  label: string;
  value: string;
  element: PageElement;
  /** What it's remembered by when the bot filled it in; else 0. */
  mark: number;
}

export const isWebAddress = (url: string): boolean => /^https?:$/.test(protocolOf(url));

/** Names that only mean something in a network of one's own. "box" is one everybody can register, so routers by their whole name. */
const INSIDE_NAMES = /(?:^|\.)(?:localhost|local|localdomain|lan|internal|intranet|private|corp|home|home\.arpa|test|(?:fritz|easy|o2|speedport)\.(?:box|ip))$/i;
const INSIDE_NUMBERS = /^(?:0|10|127|22[4-9]|2[34]\d|25[0-5])\.|^169\.254\.|^192\.168\.|^172\.(?:1[6-9]|2\d|3[01])\.|^100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./;
/** This computer, a network of one's own, or a number of the older internet in the newer one's: nobody links to those. */
const INSIDE_IPV6 = /^(?:::|f[cdef]|64:ff9b:)/i;

/** An address of this computer or the network it's in, by what it says: the person's router, printer, or a program running here. */
export function isInside(url: string): boolean {
  try {
    const host = new URL(url).hostname.replace(/^\[|\]$/g, "").replace(/\.$/, "");
    if (host.includes(":")) return INSIDE_IPV6.test(host);
    return !host.includes(".") || INSIDE_NAMES.test(host) || INSIDE_NUMBERS.test(host);
  } catch {
    return true;
  }
}

export function siteOf(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return "";
  }
}

/** "example.com" and "www.example.com" are one site to people, and sites send from one to the other all the time. */
export const isSameSite = (one: string, other: string): boolean => one !== "" && one.replace(/^www\./, "") === other.replace(/^www\./, "");

/** The same document, at the same address: what comes after a # is only a spot on it. */
export const samePlace = (one: Place, other: Place | null): boolean => one.document === other?.document && one.address.split("#")[0] === other.address.split("#")[0];

function protocolOf(url: string): string {
  try {
    return new URL(url).protocol;
  } catch {
    return "";
  }
}

const TEXT_INPUTS = new Set(["", "text", "email", "tel", "url", "number", "search", "date", "time", "datetime-local", "month", "week"]);
/** What only the person themself types: their password, their card, their bank account, the code on their phone. */
const PRIVATE_FIELD = /(?:^|\s)(?:cc-[a-z-]+|one-time-code|current-password|new-password)(?:\s|$)/;
const PLAIN_FIELD = /(?:^|\s)(?:postal-code|address-\S+|street-address|country\S*|bday\S*)(?:\s|$)/;
const CARD_SHAPE = /(?:[\dx•*]{4}[ -]){3}[\dx•*]{1,4}/i;

export function isPrivate(el: PageElement): boolean {
  if ((el.tag === "input" && el.type === "password") || PRIVATE_FIELD.test(el.autocomplete)) return true;
  if (!isField(el) || PLAIN_FIELD.test(el.autocomplete)) return false;
  const names = `${el.name} · ${el.hints}`;
  return soundsPrivate(names) || CARD_SHAPE.test(names) || (el.digits && soundsLikeCode(names));
}
export const isLink = (el: PageElement): boolean => el.tag === "a" && isWebAddress(el.href);
export const isDropdown = (el: PageElement): boolean => el.tag === "select";
export const isField = (el: PageElement): boolean => el.editable || el.tag === "textarea" || el.role === "textbox" || el.role === "searchbox" || el.role === "combobox" || (el.tag === "input" && TEXT_INPUTS.has(el.type));
/**
 * Pressing it, or Enter in it, only searches: the page says so, or its form says that it's sent as an address. A form
 * that says nothing can do anything, and most do: that's how apps are written.
 */
export const onlySearches = (el: PageElement): boolean => !(el.form?.method === "get" && formSoundsFinal(el.form.to)) && (el.searches ? el.form?.method !== "post" : el.form?.method === "get" && (el.submits || !soundsFinal(el.form.button)));
/** A box whose Enter only searches. */
export const isSearchBox = (el: PageElement): boolean => (el.role === "searchbox" || (el.tag === "input" && ["", "text", "search"].includes(el.type))) && onlySearches(el);

/** What people would call it. */
export function kindOf(el: PageElement): string {
  if (isPrivate(el)) return "private field";
  if (isLink(el)) return "link";
  if (isSearchBox(el)) return "search box";
  if (isDropdown(el)) return "dropdown";
  if (["checkbox", "radio"].includes(el.type) || ["checkbox", "radio", "switch"].includes(el.role)) return el.role || el.type;
  if (isField(el)) return "text box";
  return "button";
}

/** Whether the agent's words for an element hold its whole label, so that a card a person approves names what's really there. */
export function isCalled(el: PageElement, words: string): boolean {
  const mine = plain(el.name);
  return mine !== "" && ` ${plain(words)} `.includes(` ${mine} `);
}

const plain = (text: string): string => text.toLowerCase().replace(/["'“”‘’]/g, " ").replace(/\s+/g, " ").trim();

/** The page as the agent reads it: a part of its text, and with the first part what can be used on it. */
export function pageText(view: PageView, start = 0): string {
  const part = view.text.slice(start, start + TEXT_CHARS);
  const lines = [`Address: ${view.url}`, `Title: ${view.title}`, ...(view.notes ?? []), "", part];
  if (start + TEXT_CHARS < view.text.length) lines.push(`[More text: read on with browser__read and start ${start + TEXT_CHARS}]`);
  if (start === 0) {
    lines.push("", view.elements.length > 0 ? "What you can use, by number:" : "There's nothing to click on this page.");
    lines.push(...view.elements.map((el) => `[${el.ref}] ${kindOf(el)}${el.name ? ` "${el.name}"` : ""}${el.around ? `, in: ${el.around}` : ""}${isLink(el) ? ` → ${el.href.slice(0, 300)}` : ""}`));
    if (view.elements.length >= MAX_ELEMENTS) lines.push(`[Only the first ${MAX_ELEMENTS} are listed]`);
  }
  return lines.join("\n");
}
