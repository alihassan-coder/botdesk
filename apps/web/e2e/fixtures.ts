import { test as base, expect, type Page } from "@playwright/test";

/*
 * Most tests start signed in as the demo owner (Ali), the way you'd be after signing in once.
 * The session is saved in the browser before any page loads. Auth tests (auth.desktop.spec.ts)
 * use Playwright's plain `test` instead, so they start signed out.
 */
const ALI = { id: "u_me", name: "Ali Hassan", email: "ali@acme.dev", handle: "ali", role: "owner", presence: "online" };

export const test = base.extend({
  page: async ({ page }, provide) => {
    await page.addInitScript((user) => {
      if (!sessionStorage.getItem("e2e.signedOut")) localStorage.setItem("botdesk.session", JSON.stringify({ user }));
    }, ALI);
    await provide(page);
  },
});

/** A chat's messages. The chat list beside it shows the newest one too, so `page.getByText` finds both. */
export const conversation = (page: Page, title: string) => page.getByRole("region", { name: `Conversation with ${title}` });

export { expect };
