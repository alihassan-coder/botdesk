import { useState } from "react";
import Link from "next/link";
import { AlarmClock, AlarmClockCheck, AlarmClockOff, ChevronDown, MessageSquare, Play, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { actions, useBot, useCurrentUser } from "@/data/store";
import type { FollowUp } from "@/data/types";
import { useNow } from "@/hooks/use-now";
import { followUpEnd, followUpState, quietChecks } from "@/lib/follow-ups";
import { cn } from "@/lib/utils";

const ICON = { waiting: AlarmClock, came_back: AlarmClockCheck, cancelled: AlarmClockOff, missed: AlarmClockOff };

/**
 * One time at which a bot comes back by itself (ADR 0054): for what, when, and what it will do then. While it waits,
 * anyone in the chat can cancel it, and the person it's for can have it now. Once it's over it stays as a record.
 * In a list it also says which bot, and links to its chat.
 */
export function FollowUpCard({ followUp, inList = false }: { followUp: FollowUp; inList?: boolean }) {
  const now = useNow();
  const bot = useBot(followUp.botId);
  const { status, title } = followUp;
  const Icon = ICON[status];
  const canStart = status === "waiting" || status === "missed";
  const quiet = now === null ? undefined : quietChecks(followUp, now);
  const end = now === null ? undefined : followUpEnd(followUp, now);

  return (
    <article
      aria-label={`Follow-up: ${title}`}
      className={cn("flex w-full gap-3 rounded-2xl border bg-card p-3.5 text-sm", !inList && "max-w-[560px]")}
    >
      <Icon aria-hidden className={cn("mt-0.5 size-4 shrink-0", status === "waiting" ? "text-brand" : "text-muted-foreground")} />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <h3 className={cn("font-medium text-pretty wrap-anywhere", !canStart && "text-muted-foreground")}>{title}</h3>
        {/* Said again when it changes: it came back, or somebody cancelled it. */}
        <p aria-live="polite" className={cn("text-pretty text-muted-foreground", status === "missed" && "text-destructive")}>
          {now !== null && followUpState(followUp, now, inList ? bot?.name : undefined)}
        </p>
        {quiet && <p className="text-xs text-pretty text-muted-foreground">{quiet}</p>}
        {end && <p className="text-xs text-muted-foreground">{end}</p>}
        <WhatItDoes instructions={followUp.instructions} isOver={!canStart} />
        {(canStart || inList) && <FollowUpActions followUp={followUp} inList={inList} />}
      </div>
    </article>
  );
}

function WhatItDoes({ instructions, isOver }: { instructions: string; isOver: boolean }) {
  return (
    <Collapsible className="group/what mt-1">
      <CollapsibleTrigger className="tap-target flex items-center gap-1 rounded-md text-xs font-medium text-muted-foreground hover:text-foreground">
        <ChevronDown aria-hidden className="size-3.5 transition-transform duration-200 ease-out group-data-[state=open]/what:rotate-180 motion-reduce:transition-none" />
        {isOver ? "What it was for" : "What it will do"}
      </CollapsibleTrigger>
      <CollapsibleContent>
        <p className="mt-1 text-[13px] text-pretty wrap-anywhere whitespace-pre-line text-muted-foreground">{instructions}</p>
      </CollapsibleContent>
    </Collapsible>
  );
}

function FollowUpActions({ followUp, inList }: { followUp: FollowUp; inList: boolean }) {
  const isMine = useCurrentUser().id === followUp.requesterId;
  const [busy, setBusy] = useState(false);
  const { id, status, title } = followUp;

  async function press(action: () => ReturnType<typeof actions.cancelFollowUp>, done?: string) {
    setBusy(true);
    const result = await action();
    setBusy(false);
    if (!result.ok) toast.error(result.error);
    else if (done) toast.success(done);
  }

  return (
    <div className="mt-2 flex flex-wrap gap-1">
      {isMine && (
        <Button variant="outline" size="sm" disabled={busy} aria-label={`Run now: ${title}`} onClick={() => void press(() => actions.runFollowUpNow(id), inList ? "It's running. The reply will be in its chat." : undefined)}>
          <Play /> Run now
        </Button>
      )}
      {status === "waiting" && (
        <Button variant="ghost" size="sm" disabled={busy} aria-label={`Cancel: ${title}`} onClick={() => void press(() => actions.cancelFollowUp(id), inList ? `“${title}” cancelled.` : undefined)}>
          <X /> Cancel
        </Button>
      )}
      {inList && (
        <Button asChild variant="ghost" size="sm">
          <Link href={`/chat/${followUp.threadId}`} aria-label={`Open chat: ${title}`}><MessageSquare /> Open chat</Link>
        </Button>
      )}
    </div>
  );
}
