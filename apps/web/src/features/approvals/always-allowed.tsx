import { useEffect, useId, useState } from "react";
import { X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useApprovalRules, useCurrentUser } from "@/data/store";
import type { ApprovalRule, Bot } from "@/data/types";

/**
 * What this bot may do without asking: its approval rules ("Always allow", ADR 0026), saved by
 * people while approving. Each says exactly what it covers. Owners, admins and whoever saved a
 * rule can remove it, and the bot asks again from its next step. Fresh each time the pane opens.
 */
export function AlwaysAllowed({ bot }: { bot: Bot }) {
  const rules = useApprovalRules(bot.id);
  const headingId = useId();
  useEffect(() => {
    void actions.loadApprovalRules(bot.id);
  }, [bot.id]);

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-2 text-sm">
      <h3 id={headingId} className="text-muted-foreground">Always allowed</h3>
      {rules?.error && rules.items.length === 0 && <p role="alert" className="text-xs text-destructive">{rules.error}</p>}
      {rules && !rules.loading && !rules.error && rules.items.length === 0 && (
        <p className="text-xs text-muted-foreground">Nothing yet. When you approve one of this bot&apos;s actions, tick Always allow and it shows here.</p>
      )}
      {rules && rules.items.length > 0 && (
        <ul aria-labelledby={headingId} className="flex flex-col gap-2">
          {rules.items.map((rule) => <RuleItem key={rule.id} rule={rule} />)}
        </ul>
      )}
    </section>
  );
}

function RuleItem({ rule }: { rule: ApprovalRule }) {
  const me = useCurrentUser();
  const [removing, setRemoving] = useState(false);
  const savedByMe = rule.createdBy === me.id;
  const canRemove = savedByMe || me.role === "owner" || me.role === "admin";
  const who = savedByMe ? "you" : (rule.createdByName ?? "a teammate");

  async function remove() {
    setRemoving(true);
    const result = await actions.removeApprovalRule(rule.botId, rule.id);
    if (!result.ok) {
      setRemoving(false);
      toast.error(result.error);
    }
  }

  return (
    <li className="flex items-start gap-3 rounded-xl border p-3">
      <div className="min-w-0 flex-1">
        <p className="font-medium">{rule.title}</p>
        <p className="text-xs text-muted-foreground break-words">
          {rule.commandPrefix ? (
            <>Commands starting with <code className="rounded bg-muted px-1 py-0.5 font-mono text-foreground">{rule.commandPrefix}</code></>
          ) : (
            "Any details"
          )}
          {rule.accountLabel && `, on ${rule.accountLabel}`}
          {` · saved by ${who}`}
        </p>
      </div>
      {canRemove && (
        <Button
          variant="ghost"
          size="icon-sm"
          className="text-muted-foreground hover:text-destructive"
          onClick={() => void remove()}
          disabled={removing}
          aria-label={`Remove: ${rule.title}${rule.commandPrefix ? `, ${rule.commandPrefix}` : ""}`}
        >
          {removing ? <Spinner /> : <X />}
        </Button>
      )}
    </li>
  );
}
