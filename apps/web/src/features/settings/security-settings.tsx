"use client";

import { useState } from "react";
import { toast } from "sonner";
import { cn } from "@/lib/utils";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { actions, useBots, useCurrentUser, useOrg } from "@/data/store";
import type { PolicyDecision, SecurityLevel } from "@/data/types";
import { RISK } from "@/features/approvals/risk";
import { BotAvatar } from "@/features/bots/bot-avatar";
import { POLICY, RISK_CLASSES, SECURITY_LEVELS, botLevelLocks, defaultLevelLocks, securityLabel } from "@/features/bots/security-levels";
import { SecurityLevelPicker } from "@/features/bots/security-level-picker";
import { looserThan } from "@/lib/security-ceiling";
import { SecurityCeiling } from "./security-ceiling";
import { SettingsSection } from "./settings-shell";

const DECISION: Record<PolicyDecision, { label: string; className: string }> = {
  auto: { label: "Runs", className: "bg-success/12 text-success" },
  ask: { label: "Asks you", className: "bg-brand/12 text-brand" },
  deny: { label: "Blocked", className: "bg-muted text-muted-foreground" },
};

async function changeLevel(botId: string, securityLevel: SecurityLevel) {
  const result = await actions.editBot(botId, { securityLevel });
  if (!result.ok) toast.error(result.error);
}

/** The org's default level for new bots, at or under the ceiling. Owners and admins change it; "saved" only once it is. */
function DefaultLevel() {
  const { defaultSecurityLevel: saved, maxSecurityLevel: ceiling } = useOrg();
  const canEdit = useCurrentUser().role !== "member";
  // The level being saved shows at once; a refusal puts the saved one back.
  const [saving, setSaving] = useState<SecurityLevel | null>(null);

  async function change(level: SecurityLevel) {
    setSaving(level);
    const result = await actions.setDefaultSecurityLevel(level);
    setSaving(null);
    if (!result.ok) return void toast.error(result.error);
    toast.success("Default security level saved");
  }

  return (
    <>
      <SecurityLevelPicker
        label="Default security level"
        value={saving ?? saved}
        max={ceiling}
        locked={defaultLevelLocks()}
        onChange={(level) => void change(level)}
        disabled={!canEdit}
      />
      {!canEdit && <p className="mt-3 text-sm text-muted-foreground">Only owners and admins can change the default.</p>}
    </>
  );
}

/** Settings → Security: the org's ceiling and default, each bot's level, and exactly what every level allows. */
export function SecuritySettings() {
  const bots = useBots();
  const ceiling = useOrg().maxSecurityLevel;
  const role = useCurrentUser().role;

  return (
    <div className="flex flex-col gap-8">
      <SettingsSection
        title="Highest level for every bot"
        description="No bot here acts above this level, whatever its own. Lowering it applies from each bot's next action, even mid-reply."
      >
        <SecurityCeiling />
      </SettingsSection>

      <SettingsSection title="Default for new bots" description="New bots start at this level. Each bot's own level can be changed below.">
        <DefaultLevel />
      </SettingsSection>

      <SettingsSection title="Your bots" description="Change how much each bot may do on its own.">
        <ul className="flex flex-col divide-y rounded-2xl border">
          {bots.map((bot) => (
            <li key={bot.id} className="flex items-center gap-3 p-3">
              <BotAvatar name={bot.name} color={bot.avatarColor} size="sm" />
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="truncate text-sm font-medium">{bot.name}</span>
                {looserThan(bot.securityLevel, ceiling) && (
                  <span className="truncate text-xs text-muted-foreground">Capped at {securityLabel(ceiling)} by the organization</span>
                )}
              </span>
              <Select value={bot.securityLevel} onValueChange={(v) => changeLevel(bot.id, v as SecurityLevel)}>
                <SelectTrigger className="w-40 @md:w-56" aria-label={`Security level for ${bot.name}`}><SelectValue /></SelectTrigger>
                <SelectContent>
                  {SECURITY_LEVELS.map((l) => {
                    // Above the ceiling, or Full access for a member, can't be picked; a bot already there still shows its own level.
                    const locked = botLevelLocks(role, bot.securityLevel)[l.value] !== undefined;
                    const unavailable = (looserThan(l.value, ceiling) || locked) && l.value !== bot.securityLevel;
                    return <SelectItem key={l.value} value={l.value} disabled={unavailable}>{l.label}</SelectItem>;
                  })}
                </SelectContent>
              </Select>
            </li>
          ))}
        </ul>
      </SettingsSection>

      <SettingsSection title="What each level allows" description="Every action an app offers has a risk. The bot's level decides what happens.">
        <div className="overflow-x-auto rounded-2xl border">
          <table className="w-full min-w-[560px] text-sm">
            <thead>
              <tr className="border-b bg-muted/40 text-left">
                <th className="p-3 font-medium">Action</th>
                {SECURITY_LEVELS.map((l) => <th key={l.value} className="p-3 font-medium">{l.label}</th>)}
              </tr>
            </thead>
            <tbody>
              {RISK_CLASSES.map((risk) => {
                const { label, icon: Icon } = RISK[risk];
                return (
                  <tr key={risk} className="border-b last:border-b-0">
                    <th scope="row" className="p-3 text-left font-normal">
                      <span className="flex items-center gap-2"><Icon className="size-4 text-muted-foreground" /> {label}</span>
                    </th>
                    {SECURITY_LEVELS.map((l) => {
                      const decision = DECISION[POLICY[l.value][risk]];
                      return (
                        <td key={l.value} className="p-3">
                          <span className={cn("rounded-full px-2 py-0.5 text-xs font-medium", decision.className)}>{decision.label}</span>
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-sm text-muted-foreground">
          Once a bot reads outside content in a run (an email, a web page), it asks before anything beyond internal notes for
          the rest of that run, at every level but Full access. Outside text can try to trick a bot; a person decides. A Full
          access bot never asks, so it acts on what it read.
        </p>
      </SettingsSection>
    </div>
  );
}
