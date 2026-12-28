/*
 * The scripts that look at a page of the bots' browser and use it (ADR 0058). They run there in a world of their own:
 * the page can't change what they do, nor see what they keep (the numbers, what the bot filled in). It can change what's
 * on it, so an element is looked at again right before anything is done with it.
 */
import { MAX_ELEMENTS, type Found } from "./page";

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
/** What has words on it of its own: they aren't what's written around a button. */
const CONTROLS = "button, select, input, textarea, option, datalist, script, style, noscript, template, [role=button], [role=menu], [role=listbox], [contenteditable=''], [contenteditable=true]";
/** One of many that are alike, or a box of its own. */
const ROWS = "tr, li, article, dialog, details, [role=row], [role=listitem], [role=article], [role=option], [role=treeitem], [role=dialog], [role=alertdialog]";
/** Of a row's words, what's looked at. */
const ROW_CHARS = 2_000;
const DESCRIBE = `
  /** The elements by their numbers in the last list. */
  const numbers = (globalThis.botdeskNumbers ??= new Map());
  const numbered = (ref) => numbers.get(ref)?.isConnected ? numbers.get(ref) : null;
  // A form's own methods can be hidden by a field called "closest", so they aren't asked for on the form itself.
  const attr = (el, name) => Element.prototype.getAttribute.call(el, name) || '';
  const around = (el, selector) => Element.prototype.closest.call(el, selector);
  const is = (el, selector) => Element.prototype.matches.call(el, selector);
  const holds = (part, node) => Node.prototype.contains.call(part, node);
  const within = (part, selector) => [...Element.prototype.querySelectorAll.call(part, selector)];
  const above = (el) => Object.getOwnPropertyDescriptor(Node.prototype, 'parentElement').get.call(el);
  const shown = (el) => {
    const box = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const tidy = (text) => (text || '').replace(/\\s+/g, ' ').trim();
  const cut = (text, most) => text.slice(0, most).toWellFormed();
  // A link to this very page (href="#") goes nowhere: what it does is up to the page's scripts, like a button.
  const page = (url) => url.split('#')[0];
  const elsewhere = (el) => el.tagName === 'A' && page(el.href) !== page(location.href);
  const sends = (el) => (el.tagName === 'BUTTON' || el.tagName === 'INPUT') && (el.type === 'submit' || el.type === 'image') && Boolean(el.form);
  /** The button that sends a form when this is pressed: itself, or the one it stands in or is the label of. */
  const pressed = (el) => [el.tagName === 'LABEL' ? el.control : around(el, 'button, input')].find((button) => button && sends(button)) || null;
  const formOf = (el) => (el.tagName !== 'FORM' && el.form) || around(el, 'form');
  const titled = (el) => ['aria-label', 'title', 'alt'].map((name) => attr(el, name));
  /** All that's on it, also what an icon in it is called. */
  const written = (el) => [...new Set([attr(el, 'aria-label'), el.innerText, el.tagName === 'INPUT' && ['submit', 'button', 'reset', 'image'].includes(el.type) ? el.value : '', attr(el, 'title'), attr(el, 'alt'), ...within(el, '[aria-label], [title], [alt], svg title').slice(0, 20).flatMap((each) => is(each, 'svg title') ? [each.textContent] : titled(each))].map(tidy).filter(Boolean))];
  /** What people see as a field's name. */
  const labelOf = (el) => tidy([attr(el, 'aria-labelledby').split(' ').map((id) => id && document.getElementById(id)).filter(Boolean).map((label) => label.innerText).join(' '), attr(el, 'aria-label'), el.labels && el.labels[0] && (holds(el.labels[0], el) ? pieces(el.labels[0], 200, el).join(' ') : el.labels[0].innerText), attr(el, 'placeholder')].find((each) => tidy(each)));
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
  /** A name for what only the site's programs read, and what looks like that. */
  const TECHNICAL = /csrf|xsrf|token|nonce|captcha|viewstate|eventvalidation|session|signature_hash|fingerprint|tracking|timestamp|utf8|(^|[_-])(ts|time|sid|hash|hmac|state|ref|gclid|utm)([_-]|$)/i;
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
    const method = form ? ((button && attr(button, 'formmethod')) || attr(form, 'method')).toLowerCase() : '';
    const address = URL.canParse(to, document.baseURI) ? new URL(to, document.baseURI) : null;
    // What's hidden in it goes along in the address, unless only the site's programs read it.
    if (address && method === 'get') for (const field of within(form, 'input[type=hidden]')) if (attr(field, 'name') && field.value.length < 200 && !TECHNICAL.test(attr(field, 'name'))) address.searchParams.append(attr(field, 'name'), field.value);
    return {
      ref, tag: el.tagName.toLowerCase(), name: cut(name, 80), words: cut(words.join(' · '), 2000),
      type: attr(el, 'type').toLowerCase(),
      role: attr(el, 'role').toLowerCase(),
      href: elsewhere(el) ? el.href : '',
      form: form ? {
        method,
        to: address ? address.href : '',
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
  const isTicked = (el) => ['checkbox', 'radio'].includes(el.type) || ['checkbox', 'radio', 'switch'].includes(attr(el, 'role'));
  const valueOf = (el) => {
    if (el.tagName === 'SELECT') return [...el.selectedOptions].map((option) => tidy(option.label || option.text)).join(', ');
    if (isTicked(el)) return (el.checked ?? attr(el, 'aria-checked') === 'true') ? 'Yes' : 'No';
    return (el.value ?? el.innerText).toWellFormed();
  };
  const optionsOf = (el) => el.tagName === 'SELECT' ? [...el.options].filter((each) => !each.disabled).slice(0, 300).map((each) => cut(tidy(each.label || each.text), 80)) : null;
  /** What's written in a part of the page, but for what's on its buttons and in its fields: a piece for each block or cell. */
  const pieces = (part, most, except) => {
    const found = [];
    const walker = document.createTreeWalker(part, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let size = 0, before = null;
    for (let node = walker.nextNode(); node && size < most; node = walker.nextNode()) {
      const isText = node.nodeType === Node.TEXT_NODE;
      const words = tidy(isText ? node.data : node.tagName === 'IMG' ? attr(node, 'alt') : '');
      const holder = isText ? above(node) : node;
      if (!words || !holder || (except && holds(except, node))) continue;
      const control = around(holder, ${JSON.stringify(CONTROLS)});
      if ((control && control !== part && holds(part, control)) || !holder.checkVisibility({ visibilityProperty: true })) continue;
      let block = holder;
      while (block !== part && ['inline', 'contents'].includes(getComputedStyle(block).display)) block = above(block);
      if (block === before) found[found.length - 1] += ' ' + words;
      else found.push(words);
      before = block;
      size += words.length;
    }
    return found;
  };
  const reads = (el) => tidy([labelOf(el), ...written(el)].join(' ')).toLowerCase();
  /** What the page's own programs tell it by. */
  const marksOf = (el) => [...el.attributes].filter(({ name }) => /^(value|name|onclick|formaction|data-([\\w-]+-)?(id|key|uuid))$/.test(name)).map(({ name, value }) => name + '=' + value).sort();
  /** The others among these that read the same: only what's around them tells them apart. Two that send one form in one way are the same thing twice. */
  const twinsOf = (el, all) => {
    const mine = reads(el);
    const isAgain = (each) => pressed(el) && pressed(each) && pressed(el).form === pressed(each).form && String(marksOf(el)) === String(marksOf(each));
    return mine ? all.filter((each) => each !== el && !holds(each, el) && !holds(el, each) && reads(each) === mine && shown(each) && !isAgain(each)) : [];
  };
  /** The row, card or dialog it stands in: as much around it as is only about this one, and says something. */
  const rowOf = (el, twins) => {
    let row = null;
    for (let part = above(el); part; part = above(part)) {
      if (twins.some((twin) => holds(part, twin))) break;
      const said = pieces(part, 400, el);
      const isMuch = said.join('').length > 300;
      if (said.length > 0 && !(row && isMuch)) row = part;
      if ((said.length > 0 && is(part, ${JSON.stringify(ROWS)})) || (row && isMuch) || part === document.body) break;
    }
    return row;
  };
  /** A short form of a text, to see whether it's still the same one. */
  const digest = (text) => {
    let one = 0xdeadbeef, two = 0x41c6ce57;
    for (let at = 0; at < text.length; at++) {
      one = Math.imul(one ^ text.charCodeAt(at), 2654435761);
      two = Math.imul(two ^ text.charCodeAt(at), 1597334677);
    }
    one = Math.imul(one ^ (one >>> 16), 2246822507) ^ Math.imul(two ^ (two >>> 13), 3266489909);
    two = Math.imul(two ^ (two >>> 16), 2246822507) ^ Math.imul(one ^ (one >>> 13), 3266489909);
    return (two >>> 0).toString(36) + '-' + (one >>> 0).toString(36);
  };
  const aboutOf = (el) => digest(JSON.stringify([describe(el, 0), marksOf(el)]));
  const isStill = (el, about) => Boolean(el) && aboutOf(el) === about;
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
  const listed = [...document.querySelectorAll(${JSON.stringify(INTERACTIVE)})].filter((el) => !el.disabled && shown(el)).slice(0, ${MAX_ELEMENTS});
  numbers.clear();
  const elements = listed.map((el, at) => {
    numbers.set(at + 1, el);
    const twins = twinsOf(el, listed);
    const row = twins.length > 0 && rowOf(el, twins);
    return { ...describe(el, at + 1), around: row ? cut(pieces(row, 100, el).join(', '), 100) : '' };
  });
  const text = ((document.body && document.body.innerText) || '').replace(/\\n{3,}/g, '\\n\\n').trim();
  return { url: location.href, title: document.title, text, elements };
})()`;

/** The element as it is now, brought into view, with a point on it to press; null when it's gone. */
export const inspect = (ref: number): string => `(() => {
  ${DESCRIBE}
  const el = numbered(${Math.trunc(ref)});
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
  const twins = twinsOf(el, [...document.querySelectorAll(${JSON.stringify(INTERACTIVE)})]);
  const row = rowOf(el, twins);
  return {
    options: optionsOf(el), ticked: isTicked(el) ? valueOf(el) === 'Yes' : null,
    element: describe(el, ${Math.trunc(ref)}), x, y, blocked: free ? '' : between(el, x, y), paying, names, about: aboutOf(el),
    row: row ? pieces(row, ${ROW_CHARS}, el) : [], isListed: twins.length > 0 || Boolean(row && is(row, ${JSON.stringify(ROWS)})),
  };
})()`;

/** The boxes over the page that an element stands in, the smallest first, with a number for each of their buttons: one may be a cookie notice. */
export const boxes = (ref: number): string => `(() => {
  ${DESCRIBE}
  const el = numbered(${Math.trunc(ref)});
  const found = [];
  if (!el) return found;
  const refOf = (each) => {
    for (const [ref, one] of numbers) if (one === each) return ref;
    const ref = Math.max(0, ...numbers.keys()) + 1;
    numbers.set(ref, each);
    return ref;
  };
  for (let part = above(el); part && part !== document.body && part !== document.documentElement; part = above(part)) {
    const called = [attr(part, 'id'), attr(part, 'class'), attr(part, 'aria-label')].join(' ');
    if (!['fixed', 'sticky', 'absolute'].includes(getComputedStyle(part).position) && !/cookie|consent|gdpr|onetrust|didomi|usercentrics/i.test(called)) continue;
    const words = pieces(part, 4000);
    const buttons = within(part, 'button, [role=button], a, input[type=submit], input[type=button]').filter((each) => shown(each) && !each.disabled && !elsewhere(each));
    // A notice is short, and nobody writes in it: more than that is the page itself.
    if (words.join('').length >= 4000 || buttons.length > 12 || within(part, 'textarea, [contenteditable], input').some((each) => isFilledIn(each) && shown(each))) break;
    found.push({ words: words.join(' · '), buttons: buttons.map((each) => ({ ref: refOf(each), label: cut([...new Set([labelOf(each), ...written(each)])].filter(Boolean).join(' · '), 200) })) });
  }
  return found;
})()`;

/**
 * Stands between a press and the page, until `DISARM`: the press goes through only when it lands on the element that was
 * looked at, as it was then. Checked when the mouse goes down, before anything on the page hears of it.
 */
export const arm = (what: Found): string => `(() => {
  ${DESCRIBE}
  const el = globalThis.botdeskPressed = numbered(${what.element.ref});
  const isSame = () => isStill(el, ${JSON.stringify(what.about)}) && !between(el, ${what.x}, ${what.y});
  if (!isSame()) return false;
  const isOn = (target) => holds(el, target) || [...(el.labels || [])].some((label) => holds(label, target));
  const guard = { began: false, isOther: false };
  const on = (event) => {
    if (!event.isTrusted) return;
    if (!guard.began) guard.isOther = !isOn(event.target) || !isSame();
    guard.began = true;
    if (!guard.isOther && isOn(event.target)) return;
    event.preventDefault();
    event.stopImmediatePropagation();
  };
  const types = ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'];
  for (const type of types) addEventListener(type, on, { capture: true });
  globalThis.botdeskGuard = { guard, off: () => types.forEach((type) => removeEventListener(type, on, { capture: true })) };
  return true;
})()`;

/** Lets the mouse go again, and answers whether the press was kept from the page. */
export const DISARM = `(() => {
  const armed = globalThis.botdeskGuard;
  globalThis.botdeskGuard = undefined;
  armed?.off();
  return armed?.guard.isOther === true;
})()`;

/**
 * Puts the cursor into a field, with all of what's in it selected, so that typing replaces it. A field for a date or
 * a time has parts of its own to type in, so it's filled in here: "filled". "" when it isn't the field that was looked at
 * any more, or can't be typed into.
 */
export const focusField = (what: Found, text: string): string => `(() => {
  ${DESCRIBE}
  const el = numbered(${what.element.ref});
  if (!isStill(el, ${JSON.stringify(what.about)})) return '';
  globalThis.botdeskPressed = el;
  el.focus();
  if (el.tagName === 'INPUT' && ['date', 'time', 'datetime-local', 'month', 'week'].includes(el.type)) {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, ${JSON.stringify(text)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return 'filled';
  }
  if (typeof el.select === 'function') el.select();
  else getSelection().selectAllChildren(el);
  if (!holds(el, document.activeElement)) return '';
  globalThis.botdeskTyped?.delete(el);
  return 'ready';
})()`;

/** The bot has typed. Answers whether the cursor is still in the field. */
export const typedInto = ({ element }: Found): string => `(() => {
  ${DESCRIBE}
  const el = numbered(${element.ref});
  if (el) globalThis.botdeskTyped?.delete(el);
  return Boolean(el) && holds(el, document.activeElement);
})()`;

/** Answers once nothing on the page has changed for a moment, or after a while anyway. */
export const QUIET = `new Promise((resolve) => {
  const done = () => { watcher.disconnect(); clearTimeout(last); resolve(document.readyState); };
  let quiet = setTimeout(done, 350);
  const last = setTimeout(done, 2500);
  const watcher = new MutationObserver(() => { clearTimeout(quiet); quiet = setTimeout(done, 350); });
  watcher.observe(document, { subtree: true, childList: true, characterData: true });
})`;

/** Picks an option of a dropdown by its words. */
export const pickOption = (what: Found, option: string): string => `(() => {
  ${DESCRIBE}
  const el = numbered(${what.element.ref});
  if (!isStill(el, ${JSON.stringify(what.about)}) || el.tagName !== 'SELECT') return false;
  const plain = (text) => text.replace(/\\s+/g, ' ').trim().toLowerCase();
  const found = [...el.options].find((each) => !each.disabled && plain(each.label || each.text) === plain(${JSON.stringify(option)}));
  if (!found) return false;
  globalThis.botdeskPressed = el;
  el.focus(); // as someone's hand does: the field before it hears that it's left, and can draw all of them anew
  if (!el.isConnected) return false;
  found.selected = true;
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
  return true;
})()`;

/** What the app hears from the scripts, each a `Told`. */
export const TELL = "botdeskPerson";

/** Something real happened in a page: a mouse or keys, the person's or the bot's own. By when it was, the app knows whose. */
export interface Told {
  at: number;
  /** "pointermove", "wheel", "pointerdown" or "keydown"; "" for `field`. */
  here: string;
  /** It's a click, or a key that presses something. */
  presses: boolean;
  /** And that on what the bot had pressed last. */
  isBots: boolean;
  /** Something came into this field, and what that is: without what was in it before. Also when the page does that itself. */
  field: string;
  value: string;
  /** A password, a card or a code. */
  isSecret: boolean;
  /** What the page calls that field: that can say so, too. */
  names: string;
}

/**
 * In every page from its beginning: tells of a person at the window, and what comes into which field, so that nobody else
 * sees what they typed. Only what a real mouse and real keys did counts as somebody's; what a page does by itself may look
 * just like typing (`execCommand`). The bot's own mouse never moves by anything, it's only somewhere else.
 *
 * Codes come in pieces: boxes beside each other that take one character each are one field, and it's a code.
 */
export const WATCH = `(() => {
  if (globalThis.botdeskTyped) return;
  const typed = (globalThis.botdeskTyped = new Map());
  const tell = (what) => { try { globalThis.${TELL}(JSON.stringify({ at: Date.now(), here: '', presses: false, isBots: false, field: '', value: '', isSecret: false, names: '', ...what })); } catch {} };
  let told = 0;
  const here = (event) => {
    if (!event.isTrusted) return;
    if (event.type === 'keydown' && ['Shift', 'Control', 'Alt', 'AltGraph', 'Meta', 'CapsLock', 'NumLock'].includes(event.key)) return; // a window is changed so, too
    const acts = event.type === 'pointerdown' || event.type === 'keydown';
    if (!acts && ((event.type === 'pointermove' && !event.movementX && !event.movementY) || Date.now() - told < 500)) return;
    if (!acts) told = Date.now();
    const [its, at] = [globalThis.botdeskPressed, event.composedPath()[0]];
    const isBots = acts && its instanceof Element && at instanceof Node && (its.contains(at) || [...(its.labels || [])].some((label) => label.contains(at)));
    // Into a text those are typed like any other letter.
    const isText = at instanceof Element && (at.isContentEditable || at.tagName === 'TEXTAREA' || (at.tagName === 'INPUT' && fieldOf(event) !== null));
    tell({ here: event.type, presses: event.type === 'pointerdown' || (!isText && (event.key === 'Enter' || event.key === ' ')), isBots });
  };
  for (const type of ['pointermove', 'pointerdown', 'wheel', 'keydown']) addEventListener(type, here, { capture: true, passive: true });

  const valueOf = (el) => String(el.value ?? el.innerText ?? '');
  const fieldOf = (event) => {
    const el = event.composedPath()[0];
    return !(el instanceof Element) || ['checkbox', 'radio', 'file', 'button', 'submit', 'reset', 'image', 'range', 'color'].includes(el.type) || el.tagName === 'SELECT' ? null : el;
  };
  const isCode = (el) => el.type === 'password' || /(^|\\s)(cc-|one-time-code|current-password|new-password)/.test(String(el.getAttribute('autocomplete')).toLowerCase())
    || ((['numeric', 'decimal'].includes(String(el.getAttribute('inputmode')).toLowerCase()) || ['tel', 'number'].includes(el.type)) && el.maxLength > 2 && el.maxLength <= 8);
  const isBox = (el, like) => ['text', 'tel', 'number', 'password'].includes(el.type) && el.offsetWidth > 0
    && (el.maxLength === 1 || (valueOf(el).length <= 1 && el.offsetWidth <= 100 && Math.abs(el.offsetWidth - like.offsetWidth) <= 2));
  /** The boxes of a code that this one stands among; none when it's a field of its own. */
  const boxesOf = (el) => {
    if (el.tagName !== 'INPUT' || !isBox(el, el)) return [];
    const all = [...Document.prototype.querySelectorAll.call(document, 'input:not([type=hidden])')];
    let from = all.indexOf(el);
    if (from < 0) return [];
    let to = from;
    while (from > 0 && isBox(all[from - 1], el)) from--;
    while (to < all.length - 1 && isBox(all[to + 1], el)) to++;
    return to - from >= 2 && to - from < 16 ? all.slice(from, to + 1) : [];
  };
  const newId = () => Math.random().toString(36).slice(2);
  const namesOf = (el) => ['aria-label', 'placeholder', 'name', 'id'].map((name) => String(el.getAttribute(name) ?? '')).concat([...(el.labels || [])].map((label) => String(label.innerText))).map((name) => name.slice(0, 100)).join(' · ');
  const before = (event) => {
    const el = event.isTrusted && fieldOf(event);
    if (el && !typed.has(el) && (el.isContentEditable || 'value' in el)) typed.set(el, { id: newId(), was: valueOf(el), isSecret: false });
  };
  for (const type of ['focusin', 'pointerdown', 'keydown', 'beforeinput']) addEventListener(type, before, { capture: true, passive: true });
  addEventListener('input', (event) => {
    const el = event.isTrusted && fieldOf(event);
    if (!el) return;
    const boxes = boxesOf(el);
    if (boxes.length > 0) {
      const code = boxes.map((each) => typed.get(each)).find((each) => each && each.isBox) || { id: newId(), was: '', isSecret: true, isBox: true };
      for (const each of boxes) typed.set(each, code);
      return tell({ field: code.id, value: boxes.map(valueOf).join(''), isSecret: true });
    }
    if (!typed.has(el)) typed.set(el, { id: newId(), was: '', isSecret: false });
    const field = typed.get(el);
    const [was, now] = [field.was, valueOf(el)];
    // What the site or the bot had put there isn't theirs: only what differs.
    let from = 0;
    while (from < was.length && from < now.length && was[from] === now[from]) from++;
    let end = 0;
    while (end < was.length - from && end < now.length - from && was.at(-1 - end) === now.at(-1 - end)) end++;
    field.isSecret ||= isCode(el);
    tell({ field: field.id, value: now.slice(from, now.length - end).slice(0, 4000), isSecret: field.isSecret, names: namesOf(el) });
  }, { capture: true });
  // A page can take what's pasted into its first box and put it into all of them itself.
  addEventListener('paste', (event) => {
    const el = event.isTrusted && fieldOf(event);
    const text = el && event.clipboardData ? event.clipboardData.getData('text').trim() : '';
    if (text) tell({ field: newId(), value: text.slice(0, 4000), isSecret: isCode(el) || boxesOf(el).length > 0, names: namesOf(el) });
  }, { capture: true });
})()`;

/**
 * For a picture of the page: how wide it is, where the element with this number is, and what's covered: what the person
 * `typed`, wherever the page shows it, and the `fields` they did it in, passwords, cards and codes, and windows of other
 * sites, which nobody can look into.
 */
export const areas = (ref: number, typed: string[], typedIn: string[]): string => `(() => {
  ${DESCRIBE}
  const boxOf = (el) => { const { x, y, width, height } = el.getBoundingClientRect(); return { x, y, width, height }; };
  const isOwn = (el) => el.type === 'password' || /(^|\\s)(cc-|one-time-code|current-password|new-password)/.test(attr(el, 'autocomplete').toLowerCase());
  const isOther = (frame) => { try { return !frame.contentDocument; } catch { return true; } };
  const theirs = ${JSON.stringify(typed)};
  const isTheirs = (text) => theirs.some((each) => text.includes(each));
  const own = [...document.querySelectorAll('input, textarea')].filter((el) => el.value && (isOwn(el) || isTheirs(el.value)));
  const fields = [...(globalThis.botdeskTyped || new Map())].filter(([el, { id }]) => el.isConnected && ${JSON.stringify(typedIn)}.includes(id)).map(([el]) => el);
  const said = [];
  if (theirs.length > 0) for (const walker = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_TEXT); walker.nextNode();) {
    if (!isTheirs(walker.currentNode.data)) continue;
    const range = document.createRange();
    range.selectNodeContents(walker.currentNode);
    said.push(...range.getClientRects());
  }
  const frames = [...document.querySelectorAll('iframe, frame, embed, object')].filter(isOther);
  const el = numbered(${Math.trunc(ref)});
  const used = el && shown(el) ? el : el && [...(el.labels || [])].find(shown);
  return { width: innerWidth, height: innerHeight, left: scrollX, top: scrollY, dense: devicePixelRatio, outline: used ? boxOf(used) : null, covers: [...[...own, ...fields, ...frames].filter(shown).map(boxOf), ...said.map(({ x, y, width, height }) => ({ x, y, width, height }))] };
})()`;
