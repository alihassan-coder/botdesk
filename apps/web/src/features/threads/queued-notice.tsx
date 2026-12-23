"use client";

import { Clock, Zap } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { actions, useBot, useQueuedRun } from "@/data/store";
import { ReadWhenDone } from "@/features/local-turns/read-when-done";

/**
 * Under your message while it waits its turn behind the reply being written (ADR 0022): who answers
 * it after their task, and Send now, which has that bot read it at its next step instead.
 */
export function QueuedNotice({ messageId }: { messageId: string }) {
  const queued = useQueuedRun(messageId);
  const bot = useBot(queued?.botId);
  const [sending, setSending] = useState(false);
  if (!queued) return null;
  if (queued.afterTurn) return <ReadWhenDone messageId={messageId} botId={queued.botId} />;
  const name = bot?.name ?? "The bot";

  if (queued.sendingNow) {
    return (
      <p className="-mt-1 flex items-center gap-1 text-xs text-muted-foreground">
        <Zap aria-hidden className="size-3" /> Sent now: {name} reads it at its next step
      </p>
    );
  }

  async function sendNow() {
    setSending(true);
    const result = await actions.sendQueuedNow(queued!.runId);
    setSending(false);
    if (!result.ok) toast.error(result.error);
  }

  return (
    <div className="-mt-1 flex items-center gap-2 text-xs text-muted-foreground">
      <span className="flex items-center gap-1">
        <Clock aria-hidden className="size-3" /> Queued: {name} answers it after this task
      </span>
      <Button size="xs" variant="outline" disabled={sending} onClick={() => void sendNow()}>
        Send now
      </Button>
    </div>
  );
}
