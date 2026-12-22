import { useState } from "react";
import { Hourglass, Laptop, Square } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useBot, useRequester, type ActiveRun } from "@/data/store";
import { useNow } from "@/hooks/use-now";
import { waitOf, waitingWords } from "@/lib/local-waits";
import { SaidOnce } from "./said-once";
import { UseAnotherModel } from "./use-another-model";

/**
 * In place of the working line while a bot waits for its plan's limit or for a computer (ADR 0040):
 * what it waits for, when it carries on, and that nothing done so far is lost. Whoever asked can hand
 * the work to another model (it's their plans and keys); anyone in the chat can stop it.
 *
 * The words follow the clock (the reset passes, tomorrow becomes today), so they aren't a live region:
 * a screen reader is told once per wait instead.
 */
export function WaitingLine({ run, hasWork }: { run: ActiveRun; hasWork: boolean }) {
  const turn = run.localTurn!;
  const bot = useBot(run.botId);
  const { isYou, whose } = useRequester({ threadId: run.threadId, requesterId: turn.requesterId, triggerMessageId: run.triggerMessageId });
  const { title, next, kept } = waitingWords(turn, { whose, handle: bot?.handle, now: useNow(), hasWork });
  const Icon = waitOf(turn) === "limit" ? Hourglass : Laptop;

  return (
    <div className="@container w-full max-w-[560px] transition-opacity duration-200 ease-out starting:opacity-0">
      <SaidOnce about={`${turn.id} ${turn.state} ${turn.agent} ${turn.resumeAt ?? ""}`} text={`${title} ${next} ${kept}`} />
      <div className="flex flex-col gap-2.5 rounded-2xl border border-dashed px-3.5 py-2.5 text-[13px] @md:flex-row @md:items-center @md:gap-3">
        <div className="flex min-w-0 flex-1 gap-3">
          <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
          <p className="min-w-0 text-pretty wrap-anywhere">
            <span className="font-medium">{title}</span> {next}
            <span className="block text-xs text-muted-foreground">{kept}</span>
          </p>
        </div>
        <div className="flex shrink-0 gap-2">
          {isYou && <UseAnotherModel run={run} hasWork={hasWork} />}
          <StopWaiting runId={run.id} botName={bot?.name ?? "the bot"} />
        </div>
      </div>
    </div>
  );
}

/** Stays pressed until the line goes: the run ends a moment after the server said yes. */
function StopWaiting({ runId, botName }: { runId: string; botName: string }) {
  const [isStopping, setIsStopping] = useState(false);

  async function stop() {
    setIsStopping(true);
    const result = await actions.stopRun(runId);
    if (result.ok) return;
    setIsStopping(false);
    toast.error(result.error);
  }

  return (
    <Button size="sm" variant="outline" className="pointer-coarse:h-11 pointer-coarse:px-4" onClick={stop} disabled={isStopping} aria-label={`Stop ${botName}`}>
      {isStopping ? <Spinner /> : <Square className="fill-current" />} Stop
    </Button>
  );
}
