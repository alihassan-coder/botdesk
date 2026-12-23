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
  first?: (page: Page) => Promise<void>;
};

const settings = ["you", "team", "models", "local-agents", "memory", "computers", "security", "usage", "notifications"];

export const SCREENS: Screen[] = [
  { name: "site", path: "/", signedOut: true, whole: true },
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
  {
    name: "bot-details",
    path: "/chat/t_inbox",
    first: async (page) => {
      const details = page.getByRole("button", { name: "Details" });
      if (await details.isVisible()) await details.click();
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
