import type { Page } from "@playwright/test";

export type Screen = {
  /** The picture's file name. */
  name: string;
  path: string;
  /** Pages people see before signing in are taken signed out. */
  signedOut?: true;
  /** The whole page, top to bottom, instead of what fits on the screen. */
  whole?: true;
  /** What to open or press first, when the interesting part isn't there right away. */
  first?: (page: Page, look: string) => Promise<void>;
};

const settings = ["you", "team", "models", "local-agents", "memory", "computers", "security", "usage", "notifications"];

export const SCREENS: Screen[] = [
  {
    name: "site",
    path: "/",
    signedOut: true,
    whole: true,
    // The hero's receipt prints once it's scrolled to: go there, wait until all of it is out, go back up.
    first: async (page) => {
      await page.getByText("Email to vicky@globex.example").scrollIntoViewIfNeeded();
      await page.waitForFunction(() => {
        const paper = document.querySelector(".check-in .receipt-paper");
        return paper && !paper.closest("[data-waiting]") && paper.getAnimations().every((each) => each.playState === "finished");
      });
      await page.evaluate(() => window.scrollTo(0, 0));
    },
  },
  { name: "downloads", path: "/downloads", signedOut: true, whole: true },
  { name: "sign-up", path: "/sign-up", signedOut: true },
  { name: "sign-in", path: "/sign-in", signedOut: true },
  { name: "welcome", path: "/welcome" },
  { name: "home", path: "/home", whole: true },
  { name: "chat-direct", path: "/chat/t_inbox" },
  { name: "chat-group", path: "/chat/t_launch" },
  { name: "chat-chief", path: "/chat/t_chief" },
  { name: "chat-code", path: "/chat/t_bugs" },
  { name: "chat-waiting", path: "/chat/t_talent" },
  { name: "chat-sales", path: "/chat/t_sales" },
  { name: "chat-expenses", path: "/chat/t_expense" },
  {
    name: "helpers-live",
    path: "/chat/t_expense",
    first: async (page) => {
      await page.getByRole("textbox", { name: /^Message/ }).fill("Compare the four tools again");
      await page.keyboard.press("Enter");
      await page.getByText("Reading tallybook.example").first().waitFor();
    },
  },
  {
    name: "helpers-done",
    path: "/chat/t_expense",
    first: async (page) => {
      const line = page.getByRole("button", { name: /^Read \d+ pages with/ }).first();
      await line.click();
      await line.evaluate((button) => button.scrollIntoView({ block: "center" }));
    },
  },
  {
    name: "receipt",
    path: "/chat/t_inbox",
    first: async (page) => {
      const receipt = page.getByRole("button", { name: /^Checked by/ }).first();
      await receipt.click();
      await receipt.evaluate((button) => button.scrollIntoView({ block: "start" }));
    },
  },
  {
    name: "bot-details",
    path: "/chat/t_inbox",
    first: async (page, look) => {
      if (look.startsWith("phone")) await page.getByRole("button", { name: "Details" }).click(); // open on a computer
    },
  },
  { name: "new-bot", path: "/bots/new" },
  { name: "marketplace", path: "/marketplace" },
  { name: "approvals", path: "/approvals" },
  { name: "routines", path: "/routines" },
  { name: "new-routine", path: "/routines/new" },
  { name: "apps", path: "/apps" },
  { name: "skills", path: "/skills" },
  { name: "files", path: "/files" },
  ...settings.map((name) => ({ name: `settings-${name}`, path: `/settings/${name}`, whole: true as const })),
];
