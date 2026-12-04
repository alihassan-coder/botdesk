import type { PolicyDecision, RiskClass, SecurityLevel } from "@/data/types";

/**
 * What each security level means, in plain words (GLOSSARY.md → Security level).
 * Shared by the create-bot form, the details pane and Settings → Security.
 */
export const SECURITY_LEVELS: { value: SecurityLevel; label: string; description: string }[] = [
  {
    value: "read-only",
    label: "Read only",
    description: "Looks things up and keeps internal notes. Never drafts, changes or sends anything in your other apps.",
  },
  {
    value: "ask-before-acting",
    label: "Ask before acting",
    description: "Reads and keeps notes on its own. Asks you before drafting, sending, spending, deleting or using a login.",
  },
  {
    value: "autonomous",
    label: "Autonomous within limits",
    description: "Drafts and sends on its own, within its budget. Still asks before spending money, deleting or using a login.",
  },
  {
    value: "full-access",
    label: "Full access",
    description:
      "Does everything without asking: sends, spends, deletes and shares, even after reading an email or web page that could trick it. Its budget and limits still apply.",
  },
];

/** Levels a picker can't offer, each with the reason it shows (on top of the organization's ceiling). */
export type LevelLocks = Partial<Record<SecurityLevel, string>>;

/** Owners and admins give a bot Full access (ADR 0030 §4); keeping it, or lowering it, is anyone's who edits the bot. */
export function botLevelLocks(role: "owner" | "admin" | "member", current?: SecurityLevel): LevelLocks {
  return role === "member" && current !== "full-access" ? { "full-access": "Only owners and admins can give a bot Full access." } : {};
}

/** Only an owner allows Full access in the organization (ADR 0030 §3); keeping it there, or lowering it, is any admin's. */
export function ceilingLevelLocks(role: "owner" | "admin" | "member", current: SecurityLevel): LevelLocks {
  return role !== "owner" && current !== "full-access" ? { "full-access": "Only owners can allow Full access." } : {};
}

/** New bots never start at Full access: a person gives it to each bot (ADR 0030 §5). */
export function defaultLevelLocks(): LevelLocks {
  return { "full-access": "New bots never start at Full access. Give it to each bot that needs it." };
}

export const securityLabel = (level: SecurityLevel) => SECURITY_LEVELS.find((l) => l.value === level)?.label ?? level;

/** Every risk class, safest first (the columns of the table in ADR 0004). */
export const RISK_CLASSES: RiskClass[] = ["read", "write-internal", "write-external", "external-send", "spend", "destructive", "credential"];

/**
 * What each level does with each kind of action: run it (auto), ask first (ask) or refuse (deny).
 * The table from ADR 0004 (and ADR 0030's Full access), the same as apps/api/src/runtime/policy.py.
 * On top of it, once a run has read outside content (it's tainted), the rules only get stricter,
 * at every level but Full access, which never asks:
 * - an action above write-internal the table would run on its own asks instead; one the table
 *   refuses stays refused (Read only still denies), so taint never turns a "deny" into "ask";
 * - a tool that can reach any address (egress "open") counts as external-send, even a read,
 *   since it could leak data in the address it calls.
 */
export const POLICY: Record<SecurityLevel, Record<RiskClass, PolicyDecision>> = {
  "read-only": row("auto", "auto", "deny", "deny", "deny", "deny", "deny"),
  "ask-before-acting": row("auto", "auto", "ask", "ask", "ask", "ask", "ask"),
  autonomous: row("auto", "auto", "auto", "auto", "ask", "ask", "ask"),
  "full-access": row("auto", "auto", "auto", "auto", "auto", "auto", "auto"),
};

function row(...decisions: PolicyDecision[]): Record<RiskClass, PolicyDecision> {
  return Object.fromEntries(RISK_CLASSES.map((risk, i) => [risk, decisions[i]])) as Record<RiskClass, PolicyDecision>;
}
