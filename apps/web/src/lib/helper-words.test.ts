import { describe, expect, it } from "vitest";
import type { Helper } from "@/data/types";
import { helperNow, helpersAside, helpersSummary } from "./helper-words";

const page = (site: string) => ({ title: site, url: `https://${site}/pricing` });
const helper = (n: number, over: Partial<Helper> = {}): Helper => ({ n, lookingFor: `Tool ${n}`, status: "done", pages: [page(`tool${n}.example`)], ...over });
const working = (n: number) => helper(n, { status: "working", pages: [] });
const failed = (n: number) => helper(n, { status: "failed", pages: [], error: "It ran out of time." });

describe("what the helpers did, in a line", () => {
  it.each([
    ["all at work", [working(0), working(1), working(2), working(3)], "Reading with 4 helpers", ""],
    ["one is back", [helper(0), working(1), working(2)], "Reading with 3 helpers", "1 of 3 done"],
    ["all are back", [helper(0), helper(1)], "Read 2 pages with 2 helpers", ""],
    ["a page two of them read counts once", [helper(0), helper(1, { pages: [page("tool0.example")] })], "Read 1 page with 2 helpers", ""],
    ["one found nothing", [helper(0), helper(1), failed(2)], "Read 2 pages with 3 helpers", "1 came back with nothing"],
    ["they looked in files, not at pages", [helper(0, { pages: [] }), helper(1, { pages: [] })], "Looked into it with 2 helpers", ""],
    ["none found anything", [failed(0), failed(1)], "All 2 helpers came back with nothing", ""],
  ])("%s", (_, helpers, summary, aside) => {
    expect([helpersSummary(helpers), helpersAside(helpers)]).toEqual([summary, aside]);
  });
});

it("says what a helper is doing now", () => {
  expect(helperNow(working(0))).toBe("Getting started");
  expect(helperNow({ ...working(0), now: { tool: "web.search", args: { query: "Xero pricing" } } })).toBe("Searching the web for “Xero pricing”");
  expect(helperNow({ ...working(0), now: { tool: "web.read", args: { url: "https://www.xero.com/uk/pricing" } } })).toBe("Reading xero.com");
});
