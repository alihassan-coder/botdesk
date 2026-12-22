import { useState } from "react";
import Link from "next/link";
import { Check, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useBot } from "@/data/store";
import type { AwayCheck } from "@/data/types";

/**
 * A run that stopped because an action may have half happened. You say whether it was done, as in its chat
 * (`RunAttentionNotice`), and the bot carries on with that answer.
 */
export function CheckRow({ check }: { check: AwayCheck }) {
  const bot = useBot(check.botId);
  const [sending, setSending] = useState<"done" | "not_done" | null>(null);

  async function answer(outcome: "done" | "not_done") {
    setSending(outcome);
    const result = await actions.resolveRun(check.runId, outcome);
    if (!result.ok) toast.error(result.error);
    // Refused too: someone may have answered it in the chat or on another device, and then it's not waiting any more.
    await actions.loadAway({ force: true });
    setSending(null);
  }

  return (
    <li className="flex flex-col gap-2 rounded-2xl border border-destructive/40 p-3 text-sm">
      <div>
        <Link href={`/chat/${check.threadId}`} className="font-medium underline-offset-4 hover:underline">{bot?.name ?? "A bot"} needs you to check something</Link>
        <p className="text-muted-foreground wrap-anywhere">{check.reason}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => void answer("done")} disabled={sending !== null}>{sending === "done" ? <Spinner /> : <Check />} It was done</Button>
        <Button size="sm" variant="outline" onClick={() => void answer("not_done")} disabled={sending !== null}>{sending === "not_done" ? <Spinner /> : <X />} It wasn&apos;t done</Button>
      </div>
    </li>
  );
}
