import type { Helper } from "@/data/types";
import { stepWords } from "./tool-words";

/** What a bot's helpers did, in one line and one by one (ADR 0047). Pure, so each sentence is easy to test. */

const helperCount = (n: number) => (n === 1 ? "1 helper" : `${n} helpers`);

/** The pages all of them read, each once. */
export const pagesRead = (helpers: Helper[]) => new Set(helpers.flatMap((h) => h.pages.map((page) => page.url))).size;

/** "Reading with 4 helpers", then "Read 9 pages with 4 helpers". */
export function helpersSummary(helpers: Helper[]): string {
  if (helpers.some((h) => h.status === "working")) return `Reading with ${helperCount(helpers.length)}`;
  if (helpers.every((h) => h.status === "failed")) return `${helpers.length === 1 ? "1 helper" : `All ${helpers.length} helpers`} came back with nothing`;
  const pages = pagesRead(helpers);
  return pages === 0 ? `Looked into it with ${helperCount(helpers.length)}` : `Read ${pages} ${pages === 1 ? "page" : "pages"} with ${helperCount(helpers.length)}`;
}

/** Next to the summary: how far they are, or how many found nothing. "" when the summary says it all. */
export function helpersAside(helpers: Helper[]): string {
  const working = helpers.filter((h) => h.status === "working").length;
  if (working > 0) return working < helpers.length ? `${helpers.length - working} of ${helpers.length} done` : "";
  const failed = helpers.filter((h) => h.status === "failed").length;
  return failed > 0 && failed < helpers.length ? `${failed} came back with nothing` : "";
}

/** What a working helper is doing: "Reading xero.com". Before its first look, it's making a start. */
export const helperNow = ({ now }: Helper): string => (now ? stepWords({ ...now, status: "running" }) : "Getting started");
