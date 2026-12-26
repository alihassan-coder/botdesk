import { kindOf, onlySearches, type Found } from "./page";
import { isBeating, isConsentService, isCounting, isDisguised, isReading, onlyAsks, type PageRequest } from "./sending";
import { MESSAGE } from "./sockets";
import { addressSoundsFinal, soundsFinal } from "./words";

/*
 * What becomes of a request a page makes in the bots' browser (ADR 0064): it goes, it waits for a person, or it's refused.
 * Nothing that can change something goes by itself, however its address reads. Pure.
 */

/** When a request comes. */
export interface Moment {
  /** The person has the window. */
  isPersons: boolean;
  /** The bot has only opened the page: nothing was pressed or typed in this tab yet. */
  isFree: boolean;
  /** The bot pressed something just now; null when it didn't. */
  press: Press | null;
}
export interface Press {
  /** By its words it does more than show something, so what's only read for it waits too. */
  isFinal: boolean;
  /** It's the most private choice of a cookie notice. */
  isConsent: boolean;
}

export interface Request {
  request: PageRequest;
  /** It's for a page. */
  isPage: boolean;
  type: string;
  /** The page it's from. */
  page: string;
}

/** `quietly`: the page goes on as before, and the bot needn't know. */
export type Fate = "goes" | "waits" | "refused" | "quietly";

/** What can do something at the other end, though it only reads. Pictures, styles and scripts are what a page is made of. */
const ASKS = new Set(["Document", "XHR", "Fetch", "Ping", "Other", "EventSource"]);
/** Of the site's own: it counts visitors, so nobody misses it. It isn't sent, but nobody is asked about it either. */
const COUNTS = /(?:^|\/)(?:analytics|telemetry|metrics|collect|beacons?|rum|csp-report|track(?:ing)?|client-?(?:logs?|errors?))\/?$/i;

export function fateOf({ request, isPage, type, page }: Request, { isPersons, isFree, press }: Moment): Fate {
  if (isPersons) return "goes";
  if (isReading(request)) return press && !press.isConsent && ASKS.has(type) && (press.isFinal || addressSoundsFinal(request.url)) ? "waits" : "goes";
  if (!isPage && (onlyAsks(request) || isCounting(request.url, page) || isBeating(request))) return "goes";
  if (isFree) return (request.method === "POST" || request.method === MESSAGE) && !isDisguised(request) && !isPage ? "goes" : "quietly";
  if (press?.isConsent) return isConsentService(request.url, page) && !isPage ? "goes" : "quietly";
  if (!isPage && COUNTS.test(new URL(request.url).pathname)) return "quietly";
  return press ? "waits" : "refused";
}

/** By what's written on it, or where it stands, pressing it does more than show something. */
export const isFinalPress = ({ element: el, paying }: Found): boolean => soundsFinal(`${el.name} · ${el.words}`) || (el.submits && !onlySearches(el)) || (paying && kindOf(el) === "button");
