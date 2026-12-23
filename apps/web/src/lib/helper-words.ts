import type { Helper, HelpersPart } from "@/data/types";
import { stepWords } from "./tool-words";

/** What a bot's helpers did, in one line and one by one (ADR 0047). Pure, so each sentence is easy to test. */

const helperCount = (n: number) => (n === 1 ? "1 helper" : `${n} helpers`);

const pageCount = (n: number) => (n === 1 ? "1 page" : `${n} pages`);
type Read = Pick<HelpersPart, "helpers" | "pagesRead">;

/** The pages all of them read, each once. */
const pagesListed = (helpers: Helper[]) => new Set(helpers.flatMap((h) => h.pages.map((page) => page.url))).size;

/** "Reading with 4 helpers", then "Read 9 pages with 4 helpers". */
export function helpersSummary({ helpers, pagesRead }: Read): string {
  if (helpers.some((h) => h.status === "working")) return `Reading with ${helperCount(helpers.length)}`;
  if (helpers.every((h) => h.status === "failed")) return `${helpers.length === 1 ? "1 helper" : `All ${helpers.length} helpers`} found nothing`;
  const pages = pagesRead ?? pagesListed(helpers);
  return pages === 0 ? `Looked into it with ${helperCount(helpers.length)}` : `Read ${pageCount(pages)} with ${helperCount(helpers.length)}`;
}

/** "and 3 more pages": those a saved reply counts but had no room to list. "" when it lists them all. */
export function pagesNotListed({ helpers, pagesRead }: Read): string {
  const more = (pagesRead ?? 0) - pagesListed(helpers);
  return more > 0 ? `and ${more} more ${more === 1 ? "page" : "pages"}` : "";
}

const SITE_CHARS = 32;

/** "xero.com". A long one is cut at its start: its end says whose site it is ("xero.com.….evil.example"). */
export function siteOf(url: string): string {
  const { hostname } = URL.canParse(url) ? new URL(url) : { hostname: "" };
  const site = hostname.replace(/^www\./, "");
  return site.length <= SITE_CHARS ? site : `…${site.slice(1 - SITE_CHARS)}`;
}

/** Next to the summary: how far they are, or how many found nothing. "" when the summary says it all. */
export function helpersAside(helpers: Helper[]): string {
  const working = helpers.filter((h) => h.status === "working").length;
  if (working > 0) return working < helpers.length ? `${helpers.length - working} of ${helpers.length} done` : "";
  const failed = helpers.filter((h) => h.status === "failed").length;
  return failed > 0 && failed < helpers.length ? `${failed} found nothing` : "";
}

/** What a working helper is doing: "Reading xero.com". Before its first look, it's making a start. */
export const helperNow = ({ now }: Helper): string => (now ? stepWords({ ...now, status: "running" }) : "Getting started");
