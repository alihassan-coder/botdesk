/*
 * The scripts that look at a page of the bots' browser and use it (ADR 0058). They run there in a world of their own:
 * the page can't change what they do, nor see what they keep (the numbers, what the bot filled in). It can change what's
 * on it, so an element is looked at again right before anything is done with it.
 */
import { MAX_ELEMENTS, ticking, type Found } from "./page";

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
/** A box over the page that wants an answer. */
const DIALOGS = "dialog[open], [role=dialog], [role=alertdialog], [aria-modal=true]";
/** Of a row's words, what's looked at. */
const ROW_CHARS = 2_000;
/** Of what a page says about a final step, what's shown on the card. */
const AROUND_CHARS = 1_500;
/** What can hold something that's sent. */
const FIELDS = "input, textarea, select, [contenteditable], [role=checkbox], [role=radio], [role=switch], [role=combobox], [role=textbox]";

const DESCRIBE = `
  /** The elements by their numbers in the last list, and the row each was seen in. */
  const numbers = (globalThis.botdeskNumbers ??= new Map());
  const rows = (globalThis.botdeskRows ??= new WeakMap());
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
  /** The fields the bot filled in, each with a mark of its own, remembered in the scripts' own world: the page can't see or change that. */
  const kept = (globalThis.botdeskFilled ??= new Map());
  const keep = (el) => {
    if (!kept.has(el)) kept.set(el, globalThis.botdeskMarks = (globalThis.botdeskMarks || 0) + 1);
    return kept.get(el);
  };
  const isTicked = (el) => ['checkbox', 'radio'].includes(el.type) || ['checkbox', 'radio', 'switch'].includes(attr(el, 'role'));
  const valueOf = (el) => {
    if (el.tagName === 'SELECT') return [...el.selectedOptions].map((option) => tidy(option.label || option.text)).join(', ');
    if (isTicked(el)) return (el.checked ?? attr(el, 'aria-checked') === 'true') ? 'Yes' : 'No';
    return (el.value ?? el.innerText).toWellFormed();
  };
  const optionsOf = (el) => el.tagName === 'SELECT' ? [...el.options].filter((each) => !each.disabled).slice(0, 300).map((each) => cut(tidy(each.label || each.text), 80)) : null;
  /** What only the person themself fills in: it stays in the page. */
  const isSecret = (el) => el.type === 'password' || /(^|\\s)(cc-|one-time-code|current-password|new-password)/.test(attr(el, 'autocomplete').toLowerCase());
  const saysSomething = (value) => /\\p{L}{2,}\\W+\\p{L}{2,}/u.test(value) || /\\S@\\S+\\.\\S/.test(value);
  /** A value nobody sees on the page, but a person would want to know of: words, or an amount. */
  const matters = (name, value) => saysSomething(value) || (!TECHNICAL.test(name) && (/^\\p{L}{3,30}$/u.test(value) ? !/^(true|false|yes|null|none|undefined|on|off)$/i.test(value) : /amount|price|total|sum|quantity|qty|recipient|account|phone|email|betrag|montant|importe|bel(ø|o)p/i.test(name)));
  /** All fields that go along when this is used: those of its form; outside one those of the box it's in, or of the page. */
  const fieldsFor = (el) => {
    const fields = [...document.querySelectorAll(${JSON.stringify(FIELDS)})].filter((field) => !(field.tagName === 'INPUT' && ['submit', 'button', 'reset', 'image'].includes(field.type)));
    for (const [field, mark] of [...kept]) {
      if (field.isConnected) continue;
      kept.delete(field);
      // The page drew it anew: what's called the same now stands for it.
      for (const again of fields) if (again.tagName === field.tagName && labelOf(again) === labelOf(field)) kept.set(again, mark);
    }
    const own = pressed(el);
    const form = own ? own.form : formOf(el);
    const box = !form && around(el, ${JSON.stringify(DIALOGS)});
    return fields.filter((field) => {
      if (field === el || (is(field, '[contenteditable]') && !field.isContentEditable) || (field.isContentEditable && above(field) && above(field).isContentEditable)) return false;
      if (form ? formOf(field) === form || (kept.has(field) && !formOf(field)) : !box || holds(box, field)) return true;
      return kept.has(field) && !form;
    });
  };
  const holdsValue = (field, value) => {
    if (kept.has(field)) return value !== '' && !(field.type === 'radio' && value === 'No');
    if (isTicked(field)) return value === 'Yes';
    if (field.tagName === 'SELECT') return tidy(value) !== '' && field.value !== '';
    return tidy(value) !== '';
  };
  /** What goes along when this is pressed, whoever filled it in: each field with what's in it. */
  const filledFor = (el) => {
    const form = pressed(el) ? pressed(el).form : formOf(el);
    const all = fieldsFor(el).map((field) => ({ field, value: valueOf(field), isHidden: field.type === 'hidden' || (!shown(field) && ![...(field.labels || [])].some(shown)) }))
      .filter(({ field, value, isHidden }) => holdsValue(field, value) && !(isHidden && !kept.has(field) && !matters(attr(field, 'name') || attr(field, 'id'), value)) && !(!form && isSearchBox(field) && !kept.has(field)));
    const seen = all.filter(({ isHidden }) => !isHidden).map(({ value }) => tidy(value));
    return all.filter(({ field, value, isHidden }) => !isHidden || kept.has(field) || !seen.includes(tidy(value))).map(({ field, value }) => {
      const name = apart(attr(field, 'name') || attr(field, 'id')).trim();
      return { label: cut(labelOf(field) || (field.tagName !== 'BUTTON' && name && name[0].toUpperCase() + name.slice(1)) || 'Text', 80), value: isSecret(field) ? '' : value, element: describe(field, 0), mark: kept.get(field) || 0 };
    });
  };
  /** The box over the page it's in: one that says so, or one that floats and is small. */
  const popupOf = (el) => {
    let box = around(el, ${JSON.stringify(DIALOGS)} + ', [role=menu], [role=listbox], [popover]');
    for (let part = above(el); part && !box && part !== document.body; part = above(part)) {
      const { position, zIndex } = getComputedStyle(part);
      if ((position === 'fixed' || (position === 'absolute' && Number(zIndex) >= 10)) && pieces(part, 1000).join('').length < 800 && within(part, 'button, a[href], [role=button]').length <= 8) box = part;
    }
    if (!box) return null;
    return {
      text: cut(pieces(box, 1000).join(' · '), 1000), buttons: buttonsIn(box, el), isDialog: !is(box, '[role=menu], [role=listbox]'),
      isPicker: within(box, '[role=grid], [role=listbox], [role=gridcell], [role=slider], [role=option]').length > 0,
    };
  };
  const buttonsIn = (part, el) => within(part, 'button, [role=button], a[href], input[type=submit], input[type=button]').filter((each) => each !== el && !holds(each, el) && !holds(el, each) && shown(each)).slice(0, 12).map((each) => cut(labelOf(each) || written(each)[0] || '', 80));
  /** What's on the buttons next to it: in the smallest part of the page that has any. */
  const besideOf = (el) => {
    for (let part = above(el), up = 0; part && up < 3; part = above(part), up++) {
      const buttons = buttonsIn(part, el);
      if (buttons.length > 0) return buttons.length <= 4 ? buttons : [];
    }
    return [];
  };
  /** Whether something goes along that the scripts can't read: another page's window, or a part that a page keeps to itself. */
  const isClosed = (el) => {
    const form = pressed(el) ? pressed(el).form : formOf(el);
    const part = form || around(el, ${JSON.stringify(DIALOGS)}) || document.body;
    const isBig = (each) => { const box = each.getBoundingClientRect(); return box.width >= 30 && box.height >= 15 && shown(each); };
    return {
      frame: within(part, 'iframe, frame, embed, object').some(isBig),
      part: within(part, '*').some((each) => each.tagName.includes('-') && isBig(each) && (each.shadowRoot ? each.shadowRoot.querySelector('input, textarea, select, [contenteditable]') : each.childNodes.length === 0)),
    };
  };
  /** What's written in a part of the page, but for what's on its buttons and in its fields: a piece for each block or cell. */
  const pieces = (part, most, except, isLeftOut = () => false) => {
    const found = [];
    const walker = document.createTreeWalker(part, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let size = 0, before = null;
    for (let node = walker.nextNode(); node && size < most; node = walker.nextNode()) {
      const isText = node.nodeType === Node.TEXT_NODE;
      const words = tidy(isText ? node.data : node.tagName === 'IMG' ? attr(node, 'alt') : '');
      const holder = isText ? above(node) : node;
      if (!words || !holder || (except && holds(except, node))) continue;
      const control = around(holder, ${JSON.stringify(CONTROLS)});
      if ((control && control !== part && holds(part, control)) || !holder.checkVisibility({ visibilityProperty: true }) || isLeftOut(holder)) continue;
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
  /** The heading above it that isn't about another row. */
  const headingOf = (el, others) => {
    for (let part = above(el); part; part = above(part)) {
      const heading = within(part, 'h1, h2, h3, h4, h5, h6, [role=heading], legend, caption').findLast((each) => {
        const row = around(each, ${JSON.stringify(ROWS)});
        return !holds(each, el) && each.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING && (!row || holds(row, el)) && !others.some((other) => other && holds(other, each)) && shown(each) && tidy(each.innerText);
      });
      if (heading) return cut(tidy(heading.innerText), 120);
    }
    return '';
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
  /** The element, and what goes along when it's used: when either is another one, so is what would be done. */
  const aboutOf = (el) => digest(JSON.stringify([describe(el, 0), marksOf(el)]));
  const alongOf = (el) => digest(JSON.stringify(fieldsFor(el).map((field) => [field, attr(field, 'name') || attr(field, 'id'), valueOf(field)]).filter(([field, name, value]) => holdsValue(field, value) && (field.type !== 'hidden' || !TECHNICAL.test(name) || saysSomething(value))).map(([field, name, value]) => [labelOf(field), name, value])));
  const isStill = (el, { about, along, row }) => Boolean(el) && aboutOf(el) === about && alongOf(el) === along && inItsRow(el, row);
  const ticking = ${ticking.toString()};
  /** Still in the row it was seen in: under the mouse a row may show more, or less, but no other words. */
  const inItsRow = (el, said) => {
    const row = rows.get(el);
    const words = (these) => these.join(' ').split(' ').filter(Boolean);
    const then = words(said), now = words(row && row.isConnected && holds(row, el) ? pieces(row, ${ROW_CHARS}, el) : []);
    const fits = (word, other) => word === other || ticking(word) === other;
    return then.length === 0 || (now.length > 0 && (now.every((word) => then.some((other) => fits(word, other))) || then.every((other) => now.some((word) => fits(word, other)))));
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
  const theirs = twins.map((twin) => rowOf(twin, [el, ...twins.filter((each) => each !== twin)]));
  const row = rowOf(el, twins);
  rows.set(el, row);
  const said = (part, its) => part ? pieces(part, ${ROW_CHARS}, its) : [];
  const mine = JSON.stringify(said(row, el));
  const alike = [el, ...twins.filter((twin, at) => JSON.stringify(said(theirs[at], twin)) === mine)].sort((one, other) => one.compareDocumentPosition(other) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1);
  const fields = filledFor(el);
  return {
    popup: popupOf(el), beside: besideOf(el), options: optionsOf(el),
    sendsAtOnce: (el.tagName === 'SELECT' || isTicked(el) || isFilledIn(el)) && /submit|__dopostback/i.test(attr(el, 'onchange') + attr(el, 'onclick')) && describe(el, 0).form?.method === 'post',
    closed: isClosed(el), ticked: isTicked(el) ? valueOf(el) === 'Yes' : null, there: [...kept].filter(([field]) => field.isConnected).map(([field, mark]) => ({ mark, isEmpty: valueOf(field) === '' })),
    element: describe(el, ${Math.trunc(ref)}), x, y, blocked: free ? '' : between(el, x, y), paying, names, filled: fields, about: aboutOf(el), along: alongOf(el),
    row: said(row, el), heading: headingOf(el, theirs), isListed: twins.length > 0 || Boolean(row && is(row, ${JSON.stringify(ROWS)})), alike: { count: alike.length, nth: alike.indexOf(el) + 1 },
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
    if (!is(part, ${JSON.stringify(DIALOGS)}) && !['fixed', 'sticky', 'absolute'].includes(getComputedStyle(part).position) && !/cookie|consent|gdpr|onetrust|didomi|usercentrics/i.test(called)) continue;
    const words = pieces(part, 4000);
    const buttons = within(part, 'button, [role=button], a, input[type=submit], input[type=button]').filter((each) => shown(each) && !each.disabled && !elsewhere(each));
    // A notice is short, and nobody writes in it: more than that is the page itself.
    if (words.join('').length >= 4000 || buttons.length > 12 || within(part, 'textarea, [contenteditable], input').some((each) => isFilledIn(each) && shown(each))) break;
    const ticked = within(part, 'input[type=checkbox], [role=switch], [role=checkbox]').some((each) => !each.disabled && attr(each, 'aria-disabled') !== 'true' && valueOf(each) === 'Yes');
    found.push({ words: words.join(' · '), ticked, buttons: buttons.map((each) => ({ ref: refOf(each), label: cut([...new Set([labelOf(each), ...written(each)])].filter(Boolean).join(' · '), 200) })) });
  }
  return found;
})()`;

/**
 * What the page says about a step that's final, in pieces: its row, card or dialog, or as much around it as fits on a
 * card, without what's in its fields. `more`: there's more of it.
 */
export const surroundings = (ref: number): string => `(() => {
  ${DESCRIBE}
  const el = numbered(${Math.trunc(ref)});
  if (!el) return null;
  const said = (part) => pieces(part, ${AROUND_CHARS} * 2, el, (holder) => {
    const label = around(holder, 'label');
    const foot = around(holder, 'nav, footer, [role=navigation], [role=contentinfo], [role=banner]');
    return Boolean((label && label.control) || (foot && foot !== part && holds(part, foot)));
  });
  const size = (words) => words.join('').length;
  const twins = twinsOf(el, [...document.querySelectorAll(${JSON.stringify(INTERACTIVE)})]);
  const row = rowOf(el, twins);
  let words = [];
  if (row && (twins.length > 0 || is(row, ${JSON.stringify(ROWS)}))) words = pieces(row, ${AROUND_CHARS} * 2, el);
  else {
    const root = around(el, ${JSON.stringify(DIALOGS)}) || around(el, 'main, [role=main]') || document.body;
    for (let part = el; part && part !== above(root); part = above(part)) {
      const more = said(part);
      if (words.length > 0 && size(more) > ${AROUND_CHARS}) break;
      words = more;
    }
  }
  const all = size(words);
  const shortened = [];
  for (let left = ${AROUND_CHARS}; words.length > 0 && left > 0; left -= shortened.at(-1).length) shortened.push(cut(words.shift(), left));
  return { words: shortened, more: all > ${AROUND_CHARS} };
})()`;

const seen = ({ about, along, row, isListed }: Found): string => JSON.stringify({ about, along, row: isListed ? row : row.map(ticking) });

/**
 * Stands between a press and the page, until `disarm`: the press goes through only when it lands on the element that was
 * agreed to, as it was then. Checked when the mouse goes down, before anything on the page hears of it. Null when it
 * isn't that one any more already; else the mark a tick box is remembered by.
 */
export const arm = (what: Found): string => `(() => {
  ${DESCRIBE}
  const el = numbered(${what.element.ref});
  const isSame = () => isStill(el, ${seen(what)}) && !between(el, ${what.x}, ${what.y});
  if (!isSame()) return { mark: null };
  globalThis.botdeskUndo = undefined;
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
  if (isTicked(el)) {
    const was = valueOf(el);
    const other = el.type === 'radio' ? [...document.querySelectorAll('input[type=radio]')].find((each) => each !== el && each.checked && each.name === el.name && each.form === el.form) : el;
    globalThis.botdeskUndo = () => valueOf(el) !== was && other && other.click();
  }
  globalThis.botdeskGuard = { guard, off: () => types.forEach((type) => removeEventListener(type, on, { capture: true })) };
  return { mark: isTicked(el) ? keep(el) : 0 };
})()`;

/** Puts back what was picked, ticked or dated last. */
export const UNDO = `(() => {
  const undo = globalThis.botdeskUndo;
  globalThis.botdeskUndo = undefined;
  if (undo) undo();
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
  if (!isStill(el, ${seen(what)})) return { state: '', mark: 0 };
  const mark = keep(el);
  globalThis.botdeskUndo = undefined;
  if (el.tagName === 'INPUT' && ['date', 'time', 'datetime-local', 'month', 'week'].includes(el.type)) {
    el.focus();
    const fill = (text) => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, text);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    };
    const was = el.value;
    globalThis.botdeskUndo = () => fill(was);
    fill(${JSON.stringify(text)});
    return { state: 'filled', mark };
  }
  el.focus();
  if (typeof el.select === 'function') el.select();
  else getSelection().selectAllChildren(el);
  return { state: holds(el, document.activeElement) ? 'ready' : '', mark };
})()`;

/** Whether Enter would still go to this field, and its form to where it went when it was looked at, with the same in it. */
export const isFocused = ({ element, along }: Found): string => `(() => {
  ${DESCRIBE}
  const el = numbered(${element.ref});
  if (!el || !holds(el, document.activeElement) || alongOf(el) !== ${JSON.stringify(along)}) return false;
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
export const pickOption = (what: Found, option: string): string => `(() => {
  ${DESCRIBE}
  const el = numbered(${what.element.ref});
  if (!isStill(el, ${seen(what)}) || el.tagName !== 'SELECT') return { picked: false, options: null, mark: 0 };
  const plain = (text) => text.replace(/\\s+/g, ' ').trim().toLowerCase();
  const found = [...el.options].find((each) => !each.disabled && plain(each.label || each.text) === plain(${JSON.stringify(option)}));
  if (!found) return { picked: false, options: [...el.options].slice(0, 40).map((each) => (each.label || each.text).trim().slice(0, 80)), mark: 0 };
  const mark = keep(el);
  const pick = (each) => {
    if (each) each.selected = true;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  };
  const was = el.selectedOptions[0];
  globalThis.botdeskUndo = () => pick(was);
  pick(found);
  return { picked: true, options: [], mark };
})()`;

