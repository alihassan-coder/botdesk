import { test as base, expect, type Page } from "@playwright/test";
import { AiAccount } from "./steps/ai";

/*
 * What every journey starts with: a browser nobody has signed in on (`page`), a second person's
 * browser when the story needs one (`friendsPage`), and an account at the stand-in AI company (`ai`).
 */
export const test = base.extend<{ ai: AiAccount; friendsPage: Page }>({
  // Playwright wants the first argument destructured, even with nothing taken from it.
  // eslint-disable-next-line no-empty-pattern
  ai: async ({}, provide) => {
    await provide(await AiAccount.open());
  },
  friendsPage: async ({ browser }, provide) => {
    const context = await browser.newContext();
    await provide(await context.newPage());
    await context.close();
  },
});

export { expect };
