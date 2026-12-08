import { PALETTE, type Mood, type ShapeName } from "@botdesk/characters";

/**
 * The demo team as the landing page draws it. Each bot keeps one shape and colour on every
 * section, so a visitor can follow Inbox Manager from the hero to the approval card.
 */
export interface SiteBot {
  name: string;
  role: string;
  shape: ShapeName;
  color: string;
}

export const TEAM = {
  chief: { name: "Chief", role: "Chief of staff", shape: "squircle", color: PALETTE.ultramarine.hex },
  researcher: { name: "Researcher", role: "Research", shape: "drop", color: PALETTE.sky.hex },
  sales: { name: "Sales Outbound", role: "Outbound sales", shape: "gem", color: PALETTE.mint.hex },
  inbox: { name: "Inbox Manager", role: "Email triage", shape: "cookie", color: PALETTE.pink.hex },
  expenses: { name: "Expense Manager", role: "Finance ops", shape: "clover", color: PALETTE.sun.hex },
  bugs: { name: "Bug Fixer", role: "Engineering", shape: "arch", color: PALETTE.tangerine.hex },
} as const satisfies Record<string, SiteBot>;

/** Every status in words, so the light is never the only sign of it. */
export const MOOD_LABEL: Record<Mood, string> = {
  ready: "Ready",
  thinking: "Thinking",
  working: "Working",
  approval: "Needs your approval",
  done: "Done",
  sleeping: "Sleeping",
  attention: "Needs attention",
};
