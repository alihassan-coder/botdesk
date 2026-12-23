import type { Helper } from "../types";

/**
 * MOCK DATA: the helpers demo (ADR 0047). Ask any bot to "compare" something and it sends out four
 * helpers, which read at the same time and come back one after another; then it writes one answer.
 * The four tools are made up. Only src/data/store.ts plays it, on timers.
 */

export const trigger = /\bcompare\b/i;

export const question = "Compare Ledgerly, Tallybook, Countwise and Pennymark for the five of us: price a month, and do they read receipts?";

const page = (name: string, path: string, title: string) => ({ title, url: `https://${name.toLowerCase()}.example/${path}` });

/** What each one comes back with. */
export const helpers: Helper[] = [
  { n: 0, lookingFor: "Ledgerly: price for five, receipts", status: "done", pages: [page("Ledgerly", "pricing", "Ledgerly plans and pricing"), page("Ledgerly", "features/receipts", "Photograph a receipt, file it later")] },
  { n: 1, lookingFor: "Tallybook: price for five, receipts", status: "done", pages: [page("Tallybook", "pricing", "Tallybook pricing"), page("Tallybook", "help/receipts", "Does Tallybook read receipts?")] },
  { n: 2, lookingFor: "Countwise: price for five, receipts", status: "done", pages: [page("Countwise", "plans", "Countwise plans for teams"), page("Countwise", "receipts", "Receipts by email"), page("Countwise", "help/limits", "What counts as a user")] },
  { n: 3, lookingFor: "Pennymark: price for five, receipts", status: "failed", pages: [], error: "It ran out of time before it had read enough." },
];

export const answer =
  "**Take Ledgerly.** It reads receipts from a photo and costs the least of the ones that do.\n\n| | Five people, a month | Reads receipts |\n|---|---|---|\n| Ledgerly | $38 | Yes, from a photo |\n| Tallybook | $29 | No |\n| Countwise | $55 | Yes, by email |\n\nI couldn't get Pennymark's price: its site was too slow to read.";

const reading = (n: number, tool: string, args: Record<string, string>, read = 0): Helper => ({
  n, lookingFor: helpers[n].lookingFor, status: "working", pages: helpers[n].pages.slice(0, read), now: { tool, args },
});
const search = (n: number) => reading(n, "web.search", { query: `${helpers[n].lookingFor.split(":")[0]} pricing` });
const open = (n: number, which: number) => reading(n, "web.read", { url: helpers[n].pages[which].url }, which);

/** What changes, step by step. */
export const steps: Helper[][] = [
  helpers.map((h) => ({ n: h.n, lookingFor: h.lookingFor, status: "working", pages: [] })),
  helpers.map((h) => search(h.n)),
  [open(0, 0), open(2, 0)],
  [open(1, 0), reading(3, "web.read", { url: "https://pennymark.example/pricing" })],
  [open(0, 1), open(2, 1)],
  [helpers[0], open(1, 1)],
  [open(2, 2), helpers[1]],
  [helpers[2]],
  [helpers[3]],
];
