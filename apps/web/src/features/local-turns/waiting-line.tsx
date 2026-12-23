import type { ReactNode } from "react";
import type { ActiveRun } from "@/data/store";
import { CarryOn } from "./carry-on";
import { SaidOnce } from "./said-once";
import { SeeWhatItAsks } from "./see-what-it-asks";
import { StopWaiting } from "./stop-waiting";
import { UseAnotherModel } from "./use-another-model";
import { useWait } from "./use-wait";
import { WaitIcon } from "./wait-icon";

/**
 * In place of the working line while a bot's local turn waits (ADR 0040): what for, when it carries
 * on, and that nothing done so far is lost. Whoever asked can hand the work to another model or let
 * it take more of their plan (it's their plans and keys); anyone in the chat can stop it.
 *
 * The words follow the clock (the reset passes, tomorrow becomes today), so they aren't a live region:
 * a screen reader is told once per wait instead.
 */
export function WaitingLine({ run, hasWork }: { run: ActiveRun; hasWork: boolean }) {
  const { title, next, kept, reason, turn, bot, isYours } = useWait(run, hasWork);

  // Another model would wait for the same answer, teammate or action, so it's only offered where it helps.
  let wayOn: ReactNode = null;
  if (reason === "approval") wayOn = <SeeWhatItAsks runId={run.id} />;
  else if (reason === "ask") wayOn = isYours && <CarryOn runId={run.id} />;
  else if (reason !== "teammate" && reason !== "call") wayOn = isYours && <UseAnotherModel run={run} hasWork={hasWork} />;

  return (
    <div className="@container w-full max-w-[560px] transition-opacity duration-200 ease-out starting:opacity-0">
      <SaidOnce about={`${turn.id} ${reason} ${turn.agent} ${turn.resumeAt ?? ""}`} text={`${title} ${next} ${kept}`} />
      <div className="flex flex-col gap-2.5 rounded-2xl border border-dashed px-3.5 py-2.5 text-[13px] @md:flex-row @md:items-center @md:gap-3">
        <div className="flex min-w-0 flex-1 gap-3">
          <WaitIcon reason={reason} />
          <p className="min-w-0 text-pretty wrap-anywhere">
            <span className="font-medium">{title}</span> {next}
            <span className="block text-xs text-muted-foreground">{kept}</span>
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          {wayOn}
          <StopWaiting runId={run.id} botName={bot?.name ?? "the bot"} />
        </div>
      </div>
    </div>
  );
}
