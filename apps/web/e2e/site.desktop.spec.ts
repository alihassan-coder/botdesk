import { expect, test } from "@playwright/test";

/*
 * The front page's one moving thing: the receipt that prints under the job. "In the viewport" counts
 * only what isn't cut off, so a receipt that stopped halfway fails here.
 */
const LAST_LINE = "BotDesk found it in Gmail's Sent folder.";

test("the receipt prints when it's scrolled to, and all of it can be read in the end", async ({ page }) => {
  await page.goto("/");
  const last = page.getByText(LAST_LINE);
  await last.scrollIntoViewIfNeeded();
  await expect(last).toBeInViewport({ ratio: 0.95 });
});

test("someone who asked for less motion gets the whole receipt at once", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await expect(page.locator(".check-in .receipt-paper")).toHaveCSS("clip-path", "none", { timeout: 500 });
  const last = page.getByText(LAST_LINE);
  await last.scrollIntoViewIfNeeded();
  // Printing takes 2.6 seconds, so this only passes when nothing prints.
  await expect(last).toBeInViewport({ ratio: 0.95, timeout: 1000 });
});
