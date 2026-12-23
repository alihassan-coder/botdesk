import { useSyncExternalStore } from "react";
import { PALETTE, shapeForName } from "@botdesk/characters";
import type { SiteBot } from "./team";

/*
 * The bot a visitor names in the team section. It stands there and again behind the page's last
 * receipt, so its name lives outside both. Nothing is saved.
 */

/** Names to try, each a job and each another shape. */
export const NAMES = ["Trip Planner", "Report Writer", "News Reader", "Meeting Notes", "Lead Finder", "Invoice Chaser"];

let name = NAMES[0];
const listeners = new Set<() => void>();

function subscribe(onChange: () => void) {
  listeners.add(onChange);
  return () => void listeners.delete(onChange);
}

export function nameYourBot(next: string) {
  name = next;
  for (const listener of listeners) listener();
}

/** What was typed, and the bot it makes: its name picks its shape, as in the app. */
export function useYourBot(): { typed: string; bot: SiteBot } {
  const typed = useSyncExternalStore(subscribe, () => name, () => NAMES[0]);
  const shown = typed.trim() || "Your bot";
  return { typed, bot: { name: shown, role: "", shape: shapeForName(shown), color: PALETTE.lilac.hex } };
}
