import { describe, expect, it } from "vitest";
import type { PolicyDecision, RiskClass, SecurityLevel } from "@/data/types";
import { POLICY, RISK_CLASSES, SECURITY_LEVELS, botLevelLocks, ceilingLevelLocks, defaultLevelLocks } from "./security-levels";

const RISK_ORDER: RiskClass[] = ["read", "write-internal", "write-external", "external-send", "spend", "destructive", "credential"];

/* Every cell of ADR 0004's table (and ADR 0030's Full access), written out once more so a typo in
 * either copy shows up. Must match apps/api/src/runtime/policy.py. */
const EXPECTED: [SecurityLevel, RiskClass, PolicyDecision][] = [
  ["read-only", "read", "auto"],
  ["read-only", "write-internal", "auto"],
  ["read-only", "write-external", "deny"],
  ["read-only", "external-send", "deny"],
  ["read-only", "spend", "deny"],
  ["read-only", "destructive", "deny"],
  ["read-only", "credential", "deny"],
  ["ask-before-acting", "read", "auto"],
  ["ask-before-acting", "write-internal", "auto"],
  ["ask-before-acting", "write-external", "ask"],
  ["ask-before-acting", "external-send", "ask"],
  ["ask-before-acting", "spend", "ask"],
  ["ask-before-acting", "destructive", "ask"],
  ["ask-before-acting", "credential", "ask"],
  ["autonomous", "read", "auto"],
  ["autonomous", "write-internal", "auto"],
  ["autonomous", "write-external", "auto"],
  ["autonomous", "external-send", "auto"],
  ["autonomous", "spend", "ask"],
  ["autonomous", "destructive", "ask"],
  ["autonomous", "credential", "ask"],
  // ADR 0030: Full access runs everything, and taint asks nothing.
  ...RISK_ORDER.map((risk): [SecurityLevel, RiskClass, PolicyDecision] => ["full-access", risk, "auto"]),
];

describe("POLICY", () => {
  it.each(EXPECTED)("%s + %s → %s", (level, risk, decision) => {
    expect(POLICY[level][risk]).toBe(decision);
  });

  it("covers 4 levels × 7 risk classes and nothing else", () => {
    expect(RISK_CLASSES).toEqual(RISK_ORDER);
    expect(SECURITY_LEVELS.map((l) => l.value)).toEqual(["read-only", "ask-before-acting", "autonomous", "full-access"]);
    for (const level of SECURITY_LEVELS) expect(Object.keys(POLICY[level.value]).sort()).toEqual([...RISK_CLASSES].sort());
  });

  it("Read only is never described as drafting outside", () => {
    const readOnly = SECURITY_LEVELS.find((l) => l.value === "read-only")!.description;
    expect(readOnly).toMatch(/Never drafts/);
  });

  it("Full access says plainly that outside content can trick it", () => {
    const full = SECURITY_LEVELS.find((l) => l.value === "full-access")!.description;
    expect(full).toMatch(/without asking/);
    expect(full).toMatch(/trick/);
  });
});

describe("who may pick Full access (ADR 0030)", () => {
  it("owners and admins give it to a bot; a member keeps or lowers it but can't give it", () => {
    expect(botLevelLocks("owner")).toEqual({});
    expect(botLevelLocks("admin")).toEqual({});
    expect(botLevelLocks("member")).toEqual({ "full-access": "Only owners and admins can give a bot Full access." });
    expect(botLevelLocks("member", "full-access")).toEqual({});
  });

  it("only an owner raises the organization's highest level to it; an admin may keep it there", () => {
    expect(ceilingLevelLocks("owner", "autonomous")).toEqual({});
    expect(ceilingLevelLocks("admin", "autonomous")).toEqual({ "full-access": "Only owners can allow Full access." });
    expect(ceilingLevelLocks("admin", "full-access")).toEqual({});
  });

  it("new bots never start at it", () => {
    expect(defaultLevelLocks()).toEqual({ "full-access": "New bots never start at Full access. Give it to each bot that needs it." });
  });
});
