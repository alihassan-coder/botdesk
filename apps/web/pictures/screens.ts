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

const settings = ["you", "team", "models", "local-agents", "memory", "computers", "security", "usage", "notifications", "slack", "team/slack"];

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
  {
    name: "home-done",
    path: "/home",
    first: async (page) => {
      await page.getByRole("button", { name: /^Undo all 6/ }).click();
      await page.getByRole("region", { name: "Done", exact: true }).evaluate((done) => done.scrollIntoView({ block: "start" }));
    },
  },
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
    name: "undo-remove",
    path: "/home",
    first: async (page) => {
      await page.getByRole("button", { name: /^Undo: Saved/ }).click();
      await page.getByRole("alertdialog").waitFor();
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
  {
    name: "lesson-asked",
    path: "/chat/t_sales",
    first: async (page) => {
      await page.getByRole("group", { name: /^Lesson: Offer at most/ }).evaluate((card) => card.scrollIntoView({ block: "center" }));
    },
  },
  {
    name: "lesson-keep-both",
    path: "/chat/t_sales",
    first: async (page) => {
      const card = page.getByRole("group", { name: /^Lesson: Offer at most/ });
      await card.getByRole("button", { name: "Keep both" }).click();
      await card.evaluate((each) => each.scrollIntoView({ block: "center" }));
    },
  },
  {
    name: "lesson-edit",
    path: "/chat/t_sales",
    first: async (page) => {
      const card = page.getByRole("group", { name: /^Lesson: Offer at most/ });
      await card.getByRole("button", { name: "Edit", exact: true }).click();
      await card.evaluate((each) => each.scrollIntoView({ block: "center" }));
    },
  },
  {
    name: "lesson-remembered",
    path: "/chat/t_sales",
    first: async (page) => {
      const card = page.getByRole("group", { name: /^Lesson: Offer at most/ });
      await card.getByRole("button", { name: "Yes, remember" }).click();
      await card.getByText(/^Remembered/).waitFor();
      await card.evaluate((each) => each.scrollIntoView({ block: "center" }));
    },
  },
  {
    name: "bot-lessons",
    path: "/chat/t_sales",
    first: async (page, look) => {
      if (look.startsWith("phone")) await page.getByRole("button", { name: "Details" }).click();
      const removed = page.getByRole("button", { name: /^Removed lately/ });
      await removed.click();
      await page.getByRole("heading", { name: "What it was taught" }).evaluate((heading) => heading.scrollIntoView({ block: "start" }));
    },
  },
  {
    name: "lesson-put-back",
    path: "/chat/t_sales",
    first: async (page, look) => {
      const card = page.getByRole("group", { name: /^Lesson: Offer at most/ });
      await card.getByRole("button", { name: "Yes, remember" }).click();
      await card.getByText(/^Remembered/).waitFor();
      if (look.startsWith("phone")) await page.getByRole("button", { name: "Details" }).click();
      await page.getByRole("button", { name: /^Removed lately/ }).click();
      await page.getByRole("button", { name: /^Put back: Offer up to 15%/ }).click();
      await page.getByText(/^This brings back/).evaluate((line) => line.scrollIntoView({ block: "center" }));
    },
  },
  {
    name: "offer",
    path: "/chat/t_expense",
    first: async (page) => {
      await page.getByRole("group", { name: /^Offer: Sum up/ }).evaluate((card) => card.scrollIntoView({ block: "center" }));
    },
  },
  {
    name: "offer-yes",
    path: "/chat/t_expense",
    first: async (page) => {
      const card = page.getByRole("group", { name: /^Offer: Sum up/ });
      await card.getByRole("button", { name: "Yes", exact: true }).click();
      await card.getByText(/does this by itself now/).waitFor();
      await card.evaluate((each) => each.scrollIntoView({ block: "center" }));
    },
  },
  {
    name: "offer-no-thanks",
    path: "/chat/t_expense",
    first: async (page) => {
      const card = page.getByRole("group", { name: /^Offer: Sum up/ });
      await card.getByRole("button", { name: "No thanks" }).click();
      await card.getByText(/won't offer this again/).waitFor();
      await card.evaluate((each) => each.scrollIntoView({ block: "center" }));
    },
  },
  {
    name: "offer-change-it-first",
    path: "/chat/t_expense",
    whole: true,
    first: async (page) => {
      await page.getByRole("group", { name: /^Offer: Sum up/ }).getByRole("link", { name: "Change it first" }).click();
      await page.getByRole("heading", { name: "Create a routine" }).waitFor();
    },
  },
  { name: "new-bot", path: "/bots/new" },
  { name: "marketplace", path: "/marketplace" },
  { name: "approvals", path: "/approvals" },
  { name: "approval-from-phone", path: "/approvals/a_1", whole: true },
  {
    name: "approval-settled",
    path: "/approvals/a_1",
    first: async (page) => {
      // Decided, then opened again from the list of decided ones, as a notification tapped late would.
      await page.getByRole("button", { name: "Approve", exact: true }).click();
      await page.getByRole("link", { name: "All approvals" }).click();
      await page.waitForURL(/\/approvals$/); // or going back would leave the app
      await page.goBack();
      await page.getByRole("heading", { name: "Nothing left to do here" }).waitFor();
    },
  },
  { name: "routines", path: "/routines" },
  {
    name: "follow-ups",
    path: "/routines",
    first: async (page) => {
      await page.getByRole("heading", { name: "Follow-ups" }).evaluate((heading) => heading.scrollIntoView({ block: "start" }));
    },
  },
  {
    name: "bot-follow-ups",
    path: "/chat/t_expense",
    first: async (page, look) => {
      if (look.startsWith("phone")) await page.getByRole("button", { name: "Details" }).click();
      await page.getByRole("tab", { name: "Routines" }).click();
    },
  },
  {
    name: "edit-bot-limits",
    path: "/chat/t_inbox",
    first: async (page, look) => {
      if (look.startsWith("phone")) await page.getByRole("button", { name: "Details" }).click();
      await page.getByRole("button", { name: "Edit", exact: true }).last().click();
      const choice = page.getByRole("combobox", { name: "When a long task reaches its limit" });
      await choice.evaluate((select) => select.scrollIntoView({ block: "center" }));
    },
  },
  {
    name: "edit-bot-browser",
    path: "/chat/t_talent", // it works on a computer: only then the switch is there
    first: async (page, look) => {
      if (look.startsWith("phone")) await page.getByRole("button", { name: "Details" }).click();
      await page.getByRole("button", { name: "Edit", exact: true }).last().click();
      const browser = page.getByRole("switch", { name: "Use websites in a browser on this computer" });
      await browser.evaluate((element) => element.scrollIntoView({ block: "center" }));
    },
  },
  { name: "new-routine", path: "/routines/new" },
  { name: "apps", path: "/apps" },
  {
    name: "apps-any-api",
    path: "/apps",
    first: async (page) => {
      await page.getByRole("region", { name: "Any other app" }).evaluate((section) => section.scrollIntoView({ block: "start" }));
    },
  },
  {
    name: "connect-any-api",
    path: "/apps",
    first: async (page) => {
      await page.getByRole("region", { name: "Any other app" }).getByRole("button", { name: "Connect", exact: true }).click();
      await page.getByRole("dialog", { name: "Connect any API" }).waitFor();
    },
  },
  {
    name: "connect-any-api-bots",
    path: "/apps",
    first: async (page) => {
      await page.getByRole("region", { name: "Any other app" }).getByRole("button", { name: "Connect", exact: true }).click();
      await page.getByLabel("Name", { exact: true }).fill("Bookings");
      await page.getByLabel("Address of its API").fill("https://api.bookings.example");
      await page.getByLabel("Key", { exact: true }).fill("test-bookings-key-not-real-1234");
      await page.getByRole("dialog").getByRole("button", { name: "Connect", exact: true }).click();
      await page.getByRole("dialog", { name: "Bookings is connected" }).waitFor();
    },
  },
  { name: "skills", path: "/skills" },
  { name: "files", path: "/files" },
  {
    name: "settings-notifications-iphone",
    path: "/settings/notifications",
    whole: true,
    first: async (page) => {
      // An iPhone's browser: no notifications until BotDesk is on the home screen.
      await page.addInitScript(() => {
        Object.defineProperty(navigator, "userAgent", { get: () => "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X)" });
        Reflect.deleteProperty(window, "PushManager");
      });
      await page.reload({ waitUntil: "networkidle" });
    },
  },
  {
    name: "add-always-on",
    path: "/settings/local-agents",
    first: async (page) => {
      await page.getByRole("button", { name: "Add a computer that's always on" }).click();
      await page.getByRole("dialog").getByLabel("Command to run on the other computer").waitFor();
    },
  },
  {
    name: "settings-team-slack-keys",
    path: "/settings/team/slack",
    whole: true,
    first: async (page) => {
      await page.getByRole("button", { name: "Change keys" }).click();
      await page.getByRole("button", { name: "Check and save" }).click();
    },
  },
  ...settings.map((name) => ({ name: `settings-${name.replace("/", "-")}`, path: `/settings/${name}`, whole: true as const })),
];
