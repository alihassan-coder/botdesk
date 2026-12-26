import { isField, kindOf, onlySearches, type Found } from "./page";
import { addressSoundsFinal, soundsAgreeing, soundsClosing, soundsFinal, soundsRefusing, soundsTurning, soundsWriting } from "./words";

/*
 * What a step in the bots' browser does (ADR 0058): whether pressing something is final, and whether a request a page
 * makes only reads. When that can't be known, it counts as the one a person is asked about. Pure.
 */

/** Pressing it can't be taken back, or reaches others: by its words, by its form, or by the question it answers. */
export function isFinalPress(seen: Found): boolean {
  const { element: el, popup, beside, opener } = seen;
  const isButton = kindOf(el) === "button";
  if (soundsFinal(`${el.name} · ${el.words}`) || (el.submits && !onlySearches(el)) || (seen.paying && isButton) || seen.sendsAtOnce || seen.asks !== "") return true;
  if (!isButton || soundsRefusing(el.name) || popup?.isPicker) return false;
  // "Yes" is as final as what it's said to: the words of its dialog, and what brought that up.
  if (popup?.isDialog && (soundsFinal(popup.text) || (opener !== null && soundsFinal(opener.words)))) return true;
  return soundsAgreeing(el.name) && [...beside, ...(popup?.buttons ?? [])].some(soundsRefusing);
}

/**
 * Nobody needs to be asked: it takes a box off the page, shows the next of what's there, or opens an empty message. The
 * window sees to it that the page sends nothing for it (`Unasked`); if it wants to, it's asked about as final after all.
 */
export function isHarmlessPress(seen: Found): boolean {
  const { element: el, popup, beside, opener, filled } = seen;
  if (kindOf(el) !== "button" || el.submits || seen.paying || seen.sendsAtOnce || seen.asks !== "") return false;
  const label = `${el.name} · ${el.words}`;
  if (soundsClosing(label)) {
    // "Cancel" can be what a dialog is about: "Cancel your booking?" And what a person wrote in it isn't thrown away.
    const word = el.name.toLowerCase();
    const isIt = word.length > 1 && [popup?.text, opener?.words].some((text) => text?.toLowerCase().includes(word));
    return popup?.isDialog === true && !isIt && ![...popup.buttons, ...beside].some((other) => soundsRefusing(other) && !soundsClosing(other)) && filled.every(({ mark, element }) => mark > 0 || !isField(element));
  }
  if (soundsWriting(label)) return filled.length === 0 && seen.earlier.length === 0 && seen.notShown.length === 0;
  return soundsTurning(label) && !isFinalPress(seen);
}

/** What a page wants to send. */
export interface Sending {
  url: string;
  method: string;
  body: string;
  /** It's for a page, not only for data. */
  isPage: boolean;
}

/** Counting visitors: it says nothing for the person, and pages do it at every turn. */
const COUNTS = /analytic|telemetry|metric|\bcollect\b|beacon|\brum\b|sentry|segment\.(?:io|com)|mixpanel|amplitude|hotjar|clarity\.ms|doubleclick|datadog|newrelic|nr-data|posthog|plausible|matomo|\/(?:g\/)?collect|\/tr\/?(?:\?|$)|\/logs?\b|\/events?\b|csp-report/i;
/** Many ask for data this way too: a search, a list, a price. */
const READS = /(?:^|[/_.-])(?:search|query|filter|suggest(?:ions?)?|autocomplete|typeahead|availability|available|quote|price|prices|pricing|lookup|find|list|fetch|get|load|preview|validate|estimate|options|facets)(?:[/_.-]|$)/i;

/** Whether it only reads or counts, as far as one can tell from outside. */
export function onlyReads({ url, method, body, isPage }: Sending): boolean {
  const address = URL.canParse(url) ? new URL(url) : null;
  const isGet = /^(?:GET|HEAD|OPTIONS)$/i.test(method);
  if (isPage) return isGet; // where it leads is judged by itself
  if (!address || addressSoundsFinal(url)) return false;
  if (isGet) return true;
  if (COUNTS.test(address.host + address.pathname)) return true;
  if (/graphql|\/gql\b/i.test(address.pathname)) return isGraphQuery(body);
  return READS.test(address.pathname.replace(/([a-z])([A-Z])/g, "$1-$2"));
}

/** Where sites and the firms that make cookie notices keep what was chosen in one. */
const CONSENT = /consent|cookie|gdpr|onetrust|usercentrics|didomi|privacy-?(?:center|portal|mgmt)|trustarc|quantcast|sourcepoint|iubenda|termly|osano|axeptio|fundingchoices/i;
/** Whether it says what was chosen in a cookie notice, and nothing else. */
export function savesConsent({ url }: Sending): boolean {
  const address = URL.canParse(url) ? new URL(url) : null;
  return address !== null && CONSENT.test(address.host + address.pathname) && !/delete|remove|account|order|pay|transfer|send|message/i.test(address.pathname);
}

/** GraphQL sends all its questions as POST, and says in them whether they change anything. */
function isGraphQuery(body: string): boolean {
  try {
    const asked = [JSON.parse(body)].flat() as { query?: unknown; operationName?: unknown }[];
    return asked.every(({ query, operationName }) => (typeof query === "string" ? !/(?:^|\s|\})(?:mutation|subscription)\b/.test(query) : typeof operationName === "string" && /^(?:get|search|list|fetch|load|find|query)/i.test(operationName)));
  } catch {
    return false;
  }
}
