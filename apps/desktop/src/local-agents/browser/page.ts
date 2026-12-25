/*
 * What an agent sees of a page in the bots' browser (ADR 0058), as the server's own browser shows one
 * (`apps/api/src/browser/page.py`): its address, title, visible text, and a numbered list of what can be clicked or
 * typed into. The numbers are set on the page (`data-botdesk-ref`), so the next call finds the same element. The page
 * can change them, so an element is looked at again right before anything is done with it.
 *
 * Pure, apart from the scripts, which run in the page in a world of their own.
 */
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

export interface PageView {
  url: string;
  title: string;
  text: string;
  elements: PageElement[];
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
}

/** A field as the bot filled it, with what's in it now. */
export interface Filled {
  label: string;
  value: string;
  element: PageElement;
}

const INTERACTIVE = [
  "a[href]",
  "button",
  "input:not([type=hidden])",
  "select",
  "textarea",
  "summary",
  ...["button", "link", "tab", "menuitem", "option", "checkbox", "radio", "switch", "combobox", "searchbox", "textbox"].map((role) => `[role=${role}]`),
  "[contenteditable='']",
  "[contenteditable=true]",
].join(", ");

const DESCRIBE = `
  const numbered = (ref) => document.querySelector('[data-botdesk-ref="' + ref + '"]');
  // A form's own methods can be hidden by a field called "closest", so they aren't asked for on the form itself.
  const attr = (el, name) => Element.prototype.getAttribute.call(el, name) || '';
  const around = (el, selector) => Element.prototype.closest.call(el, selector);
  const tidy = (text) => (text || '').replace(/\\s+/g, ' ').trim();
  const cut = (text, most) => text.slice(0, most).toWellFormed();
  // A link to this very page (href="#") goes nowhere: what it does is up to the page's scripts, like a button.
  const page = (url) => url.split('#')[0];
  const elsewhere = (el) => el.tagName === 'A' && page(el.href) !== page(location.href);
  const sends = (el) => (el.tagName === 'BUTTON' || el.tagName === 'INPUT') && (el.type === 'submit' || el.type === 'image') && Boolean(el.form);
  /** The button that sends a form when this is pressed: itself, or the one it stands in or is the label of. */
  const pressed = (el) => [el.tagName === 'LABEL' ? el.control : around(el, 'button, input')].find((button) => button && sends(button)) || null;
  const formOf = (el) => (el.tagName !== 'FORM' && el.form) || around(el, 'form');
  const written = (el) => [attr(el, 'aria-label'), el.innerText, el.tagName === 'INPUT' && ['submit', 'button', 'reset', 'image'].includes(el.type) ? el.value : '', attr(el, 'title'), attr(el, 'alt')].map(tidy).filter(Boolean);
  /** What people see as a field's name. */
  const labelOf = (el) => tidy([attr(el, 'aria-labelledby').split(' ').map((id) => id && document.getElementById(id)).filter(Boolean).map((label) => label.innerText).join(' '), attr(el, 'aria-label'), el.labels && el.labels[0] && el.labels[0].innerText, attr(el, 'placeholder')].find((each) => tidy(each)));
  /** "cardNumber" and "card_number" as words. */
  const apart = (name) => name.replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[^\\p{L}\\p{N}]+/gu, ' ');
  const isSearchBox = (el) => (el.tagName === 'INPUT' && el.type === 'search') || attr(el, 'role') === 'searchbox';
  const isFilledIn = (el) => !(el.tagName === 'INPUT' && ['hidden', 'submit', 'button', 'reset', 'image', 'checkbox', 'radio'].includes(el.type));
  const forSearching = (el, form) => {
    if (isSearchBox(el) || around(el, '[role=search], search') || (form && around(form, '[role=search], search'))) return true;
    if (!form || !pressed(el)) return false;
    const fields = [...document.querySelectorAll('input, textarea, select, [contenteditable]')].filter((field) => formOf(field) === form && isFilledIn(field));
    return fields.length === 1 && isSearchBox(fields[0]);
  };
  const describe = (el, ref) => {
    const own = pressed(el);
    const form = own ? own.form : formOf(el);
    // Enter presses the form's first button that sends it, and that button's own method and address win over the form's.
    const button = own || (form && [...document.querySelectorAll('button, input')].find((each) => sends(each) && each.form === form)) || null;
    const words = written(el);
    const name = labelOf(el) || tidy([el.innerText, words[0], attr(el, 'name')].find((each) => tidy(each)));
    const digits = el.tagName === 'INPUT' && (['numeric', 'decimal'].includes(attr(el, 'inputmode').toLowerCase()) || ['tel', 'number'].includes(el.type)) && el.maxLength > 0 && el.maxLength <= 8;
    const beside = digits ? [el, el.parentElement].flatMap((each) => [each.previousSibling, each.previousElementSibling, each.nextSibling]).map((node) => node ? (node.innerText || node.data || '').slice(0, 100) : '') : [];
    const to = (button && attr(button, 'formaction')) || (form && attr(form, 'action')) || location.href;
    return {
      ref, tag: el.tagName.toLowerCase(), name: cut(name, 80), words: cut(words.join(' · '), 2000),
      type: attr(el, 'type').toLowerCase(),
      role: attr(el, 'role').toLowerCase(),
      href: elsewhere(el) ? el.href : '',
      form: form ? {
        method: ((button && attr(button, 'formmethod')) || attr(form, 'method')).toLowerCase(),
        to: URL.canParse(to, document.baseURI) ? new URL(to, document.baseURI).href : '',
        button: button ? cut(written(button).join(' · '), 200) : '',
      } : null,
      submits: Boolean(own),
      searches: Boolean(forSearching(el, form)),
      hints: ['INPUT', 'TEXTAREA'].includes(el.tagName) ? cut(tidy([attr(el, 'placeholder'), ...[attr(el, 'name'), attr(el, 'id')].map(apart), ...beside].join(' · ')), 400) : '',
      digits,
      autocomplete: attr(el, 'autocomplete').toLowerCase(),
      editable: el.isContentEditable,
    };
  };
  /** The fields the bot filled in, remembered in the scripts' own world: the page can't see or change that. */
  const kept = (globalThis.botdeskFilled ??= new Set());
  const isTicked = (el) => ['checkbox', 'radio'].includes(el.type) || ['checkbox', 'radio', 'switch'].includes(attr(el, 'role'));
  const valueOf = (el) => {
    if (el.tagName === 'SELECT') return [...el.selectedOptions].map((option) => tidy(option.label || option.text)).join(', ');
    if (isTicked(el)) return (el.checked ?? attr(el, 'aria-checked') === 'true') ? 'Yes' : 'No';
    return (el.value ?? el.innerText).toWellFormed();
  };
  /** What goes along when this is pressed. */
  const filledFor = (el) => {
    const fields = [...document.querySelectorAll('input, textarea, select, [contenteditable], [role=checkbox], [role=radio], [role=switch]')];
    for (const field of [...kept]) {
      if (field.isConnected) continue;
      kept.delete(field);
      // The page drew it anew: what's called the same now stands for it.
      for (const again of fields) if (again.tagName === field.tagName && labelOf(again) === labelOf(field)) kept.add(again);
    }
    const own = pressed(el);
    const form = own ? own.form : formOf(el);
    return fields.filter((field) => kept.has(field) && field !== el && (!form || !formOf(field) || formOf(field) === form)).map((field) => ({ label: cut(labelOf(field) || tidy(attr(field, 'name')) || 'Text', 80), value: valueOf(field), element: describe(field, 0) }));
  };
  /** What a press at this point would hit instead of the element; '' when it's the element. */
  const between = (el, x, y) => {
    const top = document.elementFromPoint(x, y);
    if (!top) return 'covered';
    if (['IFRAME', 'FRAME', 'FENCEDFRAME', 'EMBED', 'OBJECT'].includes(top.tagName)) return 'frame';
    const label = el.labels && [...el.labels].find((each) => each.contains(top));
    if (!el.contains(top) && !label) return 'covered';
    const control = around(top, ${JSON.stringify(INTERACTIVE)});
    return control && control !== el && (el.contains(control) || (label && label.contains(control))) ? 'inner' : '';
  };`;

/** Numbers what can be used on the page, and answers a PageView. What someone typed into a field isn't in it. */
export const SNAPSHOT = `(() => {
  ${DESCRIBE}
  document.querySelectorAll('[data-botdesk-ref]').forEach((el) => el.removeAttribute('data-botdesk-ref'));
  const shown = (el) => {
    const box = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const elements = [];
  for (const el of document.querySelectorAll(${JSON.stringify(INTERACTIVE)})) {
    if (elements.length >= ${MAX_ELEMENTS}) break;
    if (el.disabled || !shown(el)) continue;
    const ref = elements.length + 1;
    el.setAttribute('data-botdesk-ref', String(ref));
    elements.push(describe(el, ref));
  }
  const text = ((document.body && document.body.innerText) || '').replace(/\\n{3,}/g, '\\n\\n').trim();
  return { url: location.href, title: document.title, text, elements };
})()`;

/** The element as it is now, brought into view, with a point on it to press; null when it's gone. */
export const inspect = (ref: number): string => `(() => {
  ${DESCRIBE}
  const el = numbered("${Math.trunc(ref)}");
  if (!el) return null;
  el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  const box = el.getBoundingClientRect();
  const left = Math.max(box.left, 0), top = Math.max(box.top, 0), right = Math.min(box.right, innerWidth), bottom = Math.min(box.bottom, innerHeight);
  // The middle first, then around it: a row can have buttons of its own in it.
  const points = [0.5, 0.25, 0.75, 0.08, 0.92].flatMap((down) => [0.5, 0.25, 0.75, 0.08, 0.92].map((across) => [left + (right - left) * across, top + (bottom - top) * down]));
  const free = points.find(([x, y]) => !between(el, x, y));
  const [x, y] = free || points[0];
  const names = [...document.querySelectorAll('input')].slice(0, 100).map((field) => [labelOf(field), attr(field, 'placeholder'), apart(attr(field, 'name')), apart(attr(field, 'id'))].join(' · ')).join(' · ');
  const paying = /check-?out|payment|\\bpay\\b|billing|kasse|paiement|\\bpago\\b/i.test(location.pathname) || document.querySelector('[autocomplete*="cc-"]') !== null;
  return { element: describe(el, ${Math.trunc(ref)}), x, y, blocked: free ? '' : between(el, x, y), paying, names, filled: filledFor(el) };
})()`;

/** What `inspect` answered, as far as the page can tell. */
export type Inspected = Omit<Found, "place"> & { names: string };
/** With what's known here: which words are about a card, and what's never shown. */
export const understood = ({ names, ...found }: Inspected, place: Place): Found => ({ ...found, place, paying: found.paying || soundsLikeCard(names), filled: found.filled.filter(({ element, value }) => value !== "" && !isPrivate(element)) });

/**
 * Whether the element is still the one that was looked at, with nothing in the way of the press. `whole`: and what goes
 * along is still what was filled in, because a person agreed to that.
 */
export const stillThere = ({ element, x, y, filled }: Pick<Found, "element" | "x" | "y" | "filled">, whole: boolean): string => `(() => {
  ${DESCRIBE}
  const el = numbered("${element.ref}");
  if (!el || JSON.stringify(describe(el, ${element.ref})) !== ${JSON.stringify(JSON.stringify(element))} || between(el, ${x}, ${y})) return false;
  if (${whole} && !${JSON.stringify(filled.map(({ label, value }) => [label, value]))}.every(([label, value]) => filledFor(el).some((field) => field.label === label && field.value === value))) return false;
  if (isTicked(el)) kept.add(el);
  return true;
})()`;

/**
 * Puts the cursor into a field, with all of what's in it selected, so that typing replaces it. A field for a date or
 * a time has parts of its own to type in, so it's filled in here: "filled". "" when it isn't the field that was looked at
 * any more, or can't be typed into.
 */
export const focusField = ({ element }: Found, text: string): string => `(() => {
  ${DESCRIBE}
  const el = numbered("${element.ref}");
  if (!el || JSON.stringify(describe(el, ${element.ref})) !== ${JSON.stringify(JSON.stringify(element))}) return '';
  kept.add(el);
  if (el.tagName === 'INPUT' && ['date', 'time', 'datetime-local', 'month', 'week'].includes(el.type)) {
    el.focus();
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, ${JSON.stringify(text)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return 'filled';
  }
  el.focus();
  if (typeof el.select === 'function') el.select();
  else getSelection().selectAllChildren(el);
  return document.activeElement === el || el.contains(document.activeElement) ? 'ready' : '';
})()`;

/** Whether Enter would still go to this field, and its form to where it went when it was looked at. */
export const isFocused = ({ element }: Found): string => `(() => {
  ${DESCRIBE}
  const el = numbered("${element.ref}");
  if (!el || !(document.activeElement === el || el.contains(document.activeElement))) return false;
  const { form, searches } = describe(el, ${element.ref});
  return JSON.stringify([form && form.method, form && form.to, searches]) === ${JSON.stringify(JSON.stringify([element.form && element.form.method, element.form && element.form.to, element.searches]))};
})()`;

/** Answers once nothing on the page has changed for a moment, or after a while anyway. */
export const QUIET = `new Promise((resolve) => {
  const done = () => { watcher.disconnect(); clearTimeout(last); resolve(document.readyState); };
  let quiet = setTimeout(done, 350);
  const last = setTimeout(done, 2500);
  const watcher = new MutationObserver(() => { clearTimeout(quiet); quiet = setTimeout(done, 350); });
  watcher.observe(document, { subtree: true, childList: true, characterData: true });
})`;

/** Picks an option of a dropdown by its words; the options there are when none fits. */
export const pickOption = ({ element }: Found, option: string): string => `(() => {
  ${DESCRIBE}
  const el = numbered("${element.ref}");
  if (!el || el.tagName !== 'SELECT' || JSON.stringify(describe(el, ${element.ref})) !== ${JSON.stringify(JSON.stringify(element))}) return { picked: false, options: null };
  const plain = (text) => text.replace(/\\s+/g, ' ').trim().toLowerCase();
  const found = [...el.options].find((each) => !each.disabled && plain(each.label || each.text) === plain(${JSON.stringify(option)}));
  if (!found) return { picked: false, options: [...el.options].slice(0, 40).map((each) => (each.label || each.text).trim().slice(0, 80)) };
  kept.add(el);
  el.value = found.value;
  found.selected = true;
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
  return { picked: true, options: [] };
})()`;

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
    lines.push(...view.elements.map((el) => `[${el.ref}] ${kindOf(el)}${el.name ? ` "${el.name}"` : ""}${isLink(el) ? ` → ${el.href.slice(0, 300)}` : ""}`));
    if (view.elements.length >= MAX_ELEMENTS) lines.push(`[Only the first ${MAX_ELEMENTS} are listed]`);
  }
  return lines.join("\n");
}
