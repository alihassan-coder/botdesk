/**
 * Settings in four places, by whose thing it is, with what's rarely needed under Advanced. The section
 * links and the command palette come from here; addresses of pages that were joined redirect (next.config.ts).
 */
export interface SettingsPage {
  href: string;
  label: string;
  /** Other words people look for it by (the command palette searches them). */
  words: string;
}

export interface SettingsPlace {
  id: "you" | "team" | "ai" | "advanced";
  label: string;
  /** What's inside, in a few words. */
  hint: string;
  /** The first one is where the place opens. */
  pages: SettingsPage[];
}

export const SETTINGS_PLACES: SettingsPlace[] = [
  {
    id: "you", label: "You", hint: "Name, password, look",
    pages: [
      { href: "/settings/you", label: "Profile & look", words: "profile name handle password appearance theme dark accent colour" },
      { href: "/settings/notifications", label: "Notifications", words: "phone push buzz iphone android home screen install daily email while you were away report" },
      { href: "/settings/slack", label: "Slack", words: "connect chat message write bots messenger workspace approve" },
    ],
  },
  {
    id: "team", label: "Your team", hint: "People, name, spending",
    pages: [
      { href: "/settings/team", label: "People", words: "members invite roles organization name address" },
      { href: "/settings/usage", label: "Usage & budgets", words: "spending cost money limit" },
      { href: "/settings/team/slack", label: "Slack app", words: "slack set up workspace keys organization integration" },
    ],
  },
  {
    id: "ai", label: "AI", hint: "Models, keys, your computer",
    pages: [
      { href: "/settings/models", label: "Models & keys", words: "api key provider openai anthropic google default model" },
      { href: "/settings/local-agents", label: "Local agents", words: "claude code codex desktop app plan subscription your computer" },
    ],
  },
  {
    id: "advanced", label: "Advanced", hint: "Security, memory, storage",
    pages: [
      { href: "/settings/security", label: "Security", words: "level approvals ceiling full access" },
      { href: "/settings/memory", label: "Memory & history", words: "forget remember chat history retention delete messages" },
      { href: "/settings/computers", label: "Computers", words: "storage files browser cloud computer tracing" },
    ],
  },
];

/** The place a settings page is in. */
export const placeOf = (pathname: string) => SETTINGS_PLACES.find((place) => place.pages.some((page) => page.href === pathname));
