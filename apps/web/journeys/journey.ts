import { test as base, expect, type Page } from "@playwright/test";
import { AiAccount } from "./steps/ai";
import { Computer } from "./steps/computer";

/*
 * What every journey starts with: a browser nobody has signed in on (`page`), a second person's
 * browser when the story needs one (`friendsPage`), an account at the stand-in AI company (`ai`), and a
 * computer with the desktop app and OpenCode on it (`computer`).
 */
export const test = base.extend<{ ai: AiAccount; friendsPage: Page; computer: Computer }>({
  // Playwright wants the first argument destructured, even with nothing taken from it.
  ai: async ({}, provide) => {
    await provide(await AiAccount.open());
  },
  friendsPage: async ({ browser }, provide) => {
    const context = await browser.newContext();
    await provide(await context.newPage());
    await context.close();
  },
  computer: async ({ ai }, provide, testInfo) => {
    const computer = await Computer.start(ai);
    await provide(computer);
    await computer.stop(testInfo);
  },
});

export { expect };
