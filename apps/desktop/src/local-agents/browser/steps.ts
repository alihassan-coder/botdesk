import { kindOf, onlySearches, type Found } from "./page";
import { addressSoundsFinal, soundsAgreeing, soundsFinal, soundsRefusing } from "./words";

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

/** GraphQL sends all its questions as POST, and says in them whether they change anything. */
function isGraphQuery(body: string): boolean {
  try {
    const asked = [JSON.parse(body)].flat() as { query?: unknown; operationName?: unknown }[];
    return asked.every(({ query, operationName }) => (typeof query === "string" ? !/(?:^|\s|\})(?:mutation|subscription)\b/.test(query) : typeof operationName === "string" && /^(?:get|search|list|fetch|load|find|query)/i.test(operationName)));
  } catch {
    return false;
  }
}
