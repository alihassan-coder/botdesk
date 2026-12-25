import { useEffect, useRef, useState } from "react";
import { Check, Lock, MoreHorizontal, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { Day } from "@/components/time-ago";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { actions, useCurrentUser, type ActionResult } from "@/data/store";
import type { ActionKind } from "@/data/types";
import { lostBecause, whyItAsks } from "@/lib/trust-text";

/**
 * One kind of action on the bot's page: what it is on the left, where the bot stands with it on the right
 * (below it, when there's no room). What you can change sits in the row: have it ask again, give back
 * what it lost, or let go of a "never".
 */
export function KindRow({ kind, botId }: { kind: ActionKind; botId: string }) {
  const [busy, setBusy] = useState(false);
  const stateLine = useRef<HTMLDivElement>(null);
  const changedHere = useRef(false);

  useEffect(() => {
    // The button you used is gone with the old state: carry on from the new one.
    if (!changedHere.current) return;
    changedHere.current = false;
    stateLine.current?.focus();
  }, [kind.state]);

  async function change(action: () => Promise<ActionResult>) {
    setBusy(true);
    changedHere.current = true;
    const result = await action();
    setBusy(false);
    if (result.ok) return;
    changedHere.current = false;
    toast.error(result.error);
  }

  return (
    <li className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 p-3">
      <div className="min-w-0 flex-[1_1_9rem]">
        <p className="font-medium break-words">{kind.title}</p>
        <KindDetail kind={kind} />
      </div>
      <div className="flex items-center gap-1 text-xs text-muted-foreground">
        <div ref={stateLine} tabIndex={-1} className="flex items-center gap-1.5 rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/50">
          <KindState kind={kind} />
        </div>
        {busy ? <Spinner className="mx-1.5" /> : <KindAction kind={kind} botId={botId} onChange={change} />}
      </div>
    </li>
  );
}

function KindDetail({ kind }: { kind: ActionKind }) {
  const me = useCurrentUser();
  const { state, commandPrefix, exact, accountLabel, savedBy, why, promotion } = kind;
  const saved = state === "by-itself" && (savedBy?.id === me.id ? "you said yes" : `${savedBy?.name ?? "a teammate"} said yes`);
  const parts = [accountLabel, saved].filter(Boolean);
  return (
    <div className="text-xs break-words text-muted-foreground">
      {commandPrefix && (
        <p>{exact ? "Only the command" : "Commands starting with"} <code className="rounded bg-muted px-1 py-0.5 font-mono text-foreground">{commandPrefix}</code></p>
      )}
      {parts.length > 0 && <p>{parts.join(", ")}</p>}
      {state === "always-asks" && <p className="text-pretty">{whyItAsks(why, promotion, me.id)}</p>}
      {state === "by-itself" && kind.stillAsksWhenTainted && <p>Still asks after reading outside text</p>}
      {state === "asks-again" && promotion?.detail && <p>“{promotion.detail}”</p>}
    </div>
  );
}

/** Each state is an icon and words, never colour alone. */
function KindState({ kind }: { kind: ActionKind }) {
  const me = useCurrentUser();
  switch (kind.state) {
    case "by-itself":
      return (
        <>
          <Check className="size-3.5 shrink-0 text-success" aria-hidden />
          <span>By itself {kind.since && <>since <Day iso={kind.since} /></>}</span>
        </>
      );
    case "asks-again":
      return (
        <>
          <RotateCcw className="size-3.5 shrink-0" aria-hidden />
          <span>
            Asks again{kind.promotion && <>, since {lostBecause(kind.promotion, me.id, { here: false, self: "it" })}</>}
            {kind.promotion?.settledAt && <> <Day iso={kind.promotion.settledAt} prefix="on" /></>}
          </span>
        </>
      );
    case "on-its-way":
      return <Progress kind={kind} />;
    case "always-asks":
      return <><Lock className="size-3.5 shrink-0" aria-hidden /> Always asks</>;
  }
}

/** A dot for each approval it needs, then the same in words. With enough of them, the days still to come. */
function Progress({ kind }: { kind: ActionKind }) {
  const { approvalsNeeded, days, daysNeeded } = kind;
  const approved = Math.min(kind.approvedInARow, approvalsNeeded);
  const waitsForDays = approved === approvalsNeeded && days < daysNeeded;
  return (
    <>
      <span aria-hidden className="flex gap-0.5">
        {Array.from({ length: approvalsNeeded }, (_, i) => (
          <span key={i} className={`size-1.5 rounded-full ${i < approved ? "bg-foreground/70" : "bg-foreground/15"}`} />
        ))}
      </span>
      <span className="tabular-nums">
        {approved} of {approvalsNeeded} approved{waitsForDays && `, on ${days} of ${daysNeeded} days`}
      </span>
    </>
  );
}

function KindAction({ kind, botId, onChange }: { kind: ActionKind; botId: string; onChange: (action: () => Promise<ActionResult>) => Promise<void> }) {
  const { ruleId, promotion } = kind;
  if (ruleId && kind.canRemove) {
    return (
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-sm" className="min-h-11 min-w-11 sm:min-h-0 sm:min-w-0" aria-label={`Change: ${kind.title}${kind.commandPrefix ? `, ${kind.commandPrefix}` : ""}`}>
            <MoreHorizontal />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => void onChange(() => actions.removeApprovalRule(botId, ruleId))}>Ask me again</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    );
  }
  if (!promotion?.canAnswer) return null;
  const [label, answer] = kind.state === "asks-again" ? (["Give it back", "yes"] as const) : (["Let it ask again", "not-yet"] as const);
  return (
    <Button variant="outline" size="sm" className="ml-1 min-h-11 sm:min-h-0" onClick={() => void onChange(() => actions.answerPromotion(botId, promotion.id, answer))}>
      {label}
    </Button>
  );
}
