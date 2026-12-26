/*
 * What an agent sees of a page in the bots' browser (ADR 0058), as the server's own browser shows one
 * (`apps/api/src/browser/page.py`): its address, title, visible text, and a numbered list of what can be clicked or
 * typed into. Pure: the scripts that look are in `scripts.ts`.
 */
import { isDeepStrictEqual } from "node:util";
import { soundsFinal, soundsLikeCard, soundsLikeCode, soundsPrivate } from "./words";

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
  /** The address it goes to. */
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
  /** What the bot has filled in on this page that goes along with it: in its form, or outside any. */
  filled: Filled[];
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

/** What `inspect` answered, as far as the page can tell. */
export type Inspected = Omit<Found, "place"> & { names: string };
/** With what's known here: which words are about a card, and what's never shown. */
export const understood = ({ names, ...found }: Inspected, place: Place): Found => ({ ...found, place, paying: found.paying || soundsLikeCard(names), filled: found.filled.filter(({ element, value }) => value !== "" && !isPrivate(element)) });

/** Whether this is what was looked at before, and nothing about it is different: a person agreed to just that. */
export const isSame = (one: Found, other: Found): boolean =>
  samePlace(one.place, other.place) && one.about === other.about && one.along === other.along && isDeepStrictEqual([one.row, one.heading, one.alike], [other.row, other.heading, other.alike]);

/** A field as the bot filled it, with what's in it now. */
export interface Filled {
  label: string;
  value: string;
  element: PageElement;
}

export const isWebAddress = (url: string): boolean => /^https?:$/.test(protocolOf(url));

/** An address of this computer or the network it's in: the person's router, printer, or a program running here. */
export function isInside(url: string): boolean {
  try {
    const host = new URL(url).hostname.replace(/^\[|\]$/g, "").replace(/\.$/, "");
    if (host.includes(":")) return /^(::1?$|::ffff:|f[cd]|fe[89ab])/i.test(host);
    return !host.includes(".") || /\.(localhost|local|lan|internal|home|home\.arpa|test)$/i.test(host) || /^(0|10|127)\.|^169\.254\.|^192\.168\.|^172\.(1[6-9]|2\d|3[01])\.|^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./.test(host);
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
export const onlySearches = (el: PageElement): boolean => (el.searches ? el.form?.method !== "post" : el.form?.method === "get" && (el.submits || !soundsFinal(el.form.button)));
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
