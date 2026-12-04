import type { SecurityLevel } from "@/data/types";

/** Strictest first, as in ADR 0004 and the API's `runtime/policy.py`. */
const STRICTEST_FIRST: SecurityLevel[] = ["read-only", "ask-before-acting", "autonomous", "full-access"];

/** The strictest of these levels (GLOSSARY: "the strictest of org, bot and routine wins"), e.g. the
 * organization's ceiling and a bot's level. */
export function strictestLevel(...levels: [SecurityLevel, ...SecurityLevel[]]): SecurityLevel {
  return levels.reduce((a, b) => (STRICTEST_FIRST.indexOf(b) < STRICTEST_FIRST.indexOf(a) ? b : a));
}

/** Whether `level` lets a bot do more on its own than `ceiling` allows (the API's rule too). */
export function looserThan(level: SecurityLevel, ceiling: SecurityLevel): boolean {
  return STRICTEST_FIRST.indexOf(level) > STRICTEST_FIRST.indexOf(ceiling);
}
