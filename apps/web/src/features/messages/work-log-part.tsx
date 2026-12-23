import { Check, Circle } from "lucide-react";
import { Spinner } from "@/components/ui/spinner";
import { TraceCollapsible, TraceCollapsibleContent, TraceCollapsibleTrigger, TraceIcon, TraceLine, TraceTitle } from "@/components/ui/trace";
import type { WorkLogPart as WorkLogPartData } from "@/data/types";
import { cn } from "@/lib/utils";
import { PartCard } from "./part-card";

/**
 * The bot's plan, ticked off as it goes: how far it is, and the step it's on. Once every step is done it
 * folds into one line, unless its steps say what came of them ("✓ Inbox → 12 threads labeled").
 * `isWorking`: the reply is being written now, so the step it's on is moving (not while its bot only waits).
 */
export function WorkLogPart({ part, isWorking = false }: { part: WorkLogPartData; isWorking?: boolean }) {
  const done = part.items.filter((item) => item.done).length;
  const total = part.items.length;

  if (!isWorking && done === total && !part.items.some((item) => item.detail)) {
    return (
      <TraceCollapsible>
        <TraceCollapsibleTrigger>
          <TraceLine className="text-[13px]">
            <TraceIcon><Check className="size-3.5" /></TraceIcon>
            <TraceTitle>{part.title}: all {total} steps done</TraceTitle>
          </TraceLine>
        </TraceCollapsibleTrigger>
        <TraceCollapsibleContent>
          <Steps part={part} isWorking={false} />
        </TraceCollapsibleContent>
      </TraceCollapsible>
    );
  }

  return (
    <PartCard>
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h3 className="min-w-0 font-medium">{part.title}</h3>
        <p className="shrink-0 text-xs text-muted-foreground tabular-nums">{done} of {total} done</p>
      </div>
      <Steps part={part} isWorking={isWorking} />
    </PartCard>
  );
}

function Steps({ part, isWorking }: { part: WorkLogPartData; isWorking: boolean }) {
  return (
    <ul className="flex flex-col gap-1.5 text-sm">
      {part.items.map((item, i) => {
        const isNow = isWorking && !!item.active && !item.done;
        return (
          <li key={i} className="flex items-start gap-2" aria-current={isNow ? "step" : undefined}>
            <span className="mt-0.5 grid size-4 shrink-0 place-items-center text-muted-foreground" aria-hidden>
              {item.done ? <Check className="size-4 text-success" /> : isNow ? <Spinner className="size-3.5 text-brand motion-reduce:animate-none" /> : <Circle className="size-3.5" />}
            </span>
            <span className={cn("min-w-0", !isNow && !item.detail && "text-muted-foreground")}>
              {/* The icons are decoration; this is what a screen reader says. */}
              <span className="sr-only">{item.done ? "Done: " : isNow ? "In progress: " : "Not done yet: "}</span>
              <span className={cn((isNow || item.detail) && "font-medium text-foreground")}>{item.label}</span>
              {item.detail && <span className="text-muted-foreground"> → {item.detail}</span>}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
