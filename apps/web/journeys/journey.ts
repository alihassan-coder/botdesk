import { test as base, expect, type Page } from "@playwright/test";
import { AiAccount } from "./steps/ai";
import { Computer } from "./steps/computer";
import { OWN_TOOLS, type OwnTool } from "./steps/own-tools";

/*
 * What every journey starts with: a browser nobody has signed in on (`page`), a second person's
 * browser when the story needs one (`friendsPage`), an account at the stand-in AI company (`ai`), and a
 * computer with the desktop app and an AI tool of their own on it (`computer`; `ownTool` says which).
 */
export const test = base.extend<{ ai: AiAccount; friendsPage: Page; ownTool: OwnTool; computer: Computer }>({
  // Playwright wants the first argument destructured, even with nothing taken from it.
  ai: async ({}, provide) => {
    await provide(await AiAccount.open());
  },
  friendsPage: async ({ browser }, provide) => {
    const context = await browser.newContext();
    await provide(await context.newPage());
    await context.close();
  },
  ownTool: [OWN_TOOLS[0], { option: true }],
  computer: async ({ ai, ownTool }, provide, testInfo) => {
    const computer = await Computer.start(ownTool, ai);
    await provide(computer);
    await computer.stop(testInfo);
  },
});

export { expect };
