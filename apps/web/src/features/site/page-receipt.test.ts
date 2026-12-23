import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { describe, expect, it } from "vitest";
import { PAGE_RECEIPT } from "./page-receipt";

/** The repository's own folder, wherever the tests run from. */
function repository(from = process.cwd()): string {
  if (existsSync(join(from, "pnpm-workspace.yaml"))) return from;
  const up = dirname(from);
  if (up === from) throw new Error("Not inside the BotDesk repository");
  return repository(up);
}

/*
 * The landing page says "a test looks these up in BotDesk's code". This is that test. If one fails,
 * the page says something that isn't true any more: change the words on the page, not the test.
 */
describe("the page's receipt", () => {
  const confirmed = PAGE_RECEIPT.filter((claim) => claim.state === "confirmed");

  it.each(confirmed)("$title", ({ proof }) => {
    expect(proof, "a confirmed line needs a file that says so").toBeDefined();
    const text = readFileSync(join(repository(), proof!.file), "utf8");
    for (const words of proof!.says) expect(text).toMatch(words);
  });

  it("calls nothing confirmed that nobody looked up, and says what it couldn't confirm", () => {
    expect(confirmed.length).toBeGreaterThan(0);
    for (const claim of PAGE_RECEIPT) expect(Boolean(claim.proof)).toBe(claim.state === "confirmed");
    expect(PAGE_RECEIPT.some((claim) => claim.state === "not_confirmed")).toBe(true);
  });
});
