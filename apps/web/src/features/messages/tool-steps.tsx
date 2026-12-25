import { Ban, Check, X } from "lucide-react";
import { Spinner } from "@/components/ui/spinner";
import { TraceCollapsible, TraceCollapsibleContent, TraceCollapsibleTrigger, TraceIcon, TraceLine, TraceTitle } from "@/components/ui/trace";
import type { ToolCallPart as ToolCallPartData } from "@/data/types";
import { failedSteps, stepsSummary, stepWords } from "@/lib/tool-words";
import { useAppNames } from "./use-app-names";
import { ToolCallPart, commandOf } from "./tool-call-part";

/**
 * What the bot did between two things worth reading, folded into one line: what it's doing right now, then
 * a summary ("Searched the inbox for “invoices” and 3 more steps"). It opens to show each step, commands
 * with their output. A single plain step is just its line. Steps that changed something never get here
 * (`standsOut`).
 */
export function ToolSteps({ steps }: { steps: ToolCallPartData[] }) {
  const [only] = steps;
  const apps = useAppNames(steps);
  if (steps.length === 1 && commandOf(only) === undefined) return <ToolCallPart part={only} />;

  const running = steps.findLast((s) => s.status === "running");
  const failed = running ? "" : failedSteps(steps);
  const summary = running ? stepWords(running, apps) : stepsSummary(steps, apps);
  const Outcome = steps.some((s) => s.status === "succeeded") ? Check : steps.every((s) => s.status === "denied") ? Ban : X;

  return (
    <TraceCollapsible>
      <TraceCollapsibleTrigger>
        <TraceLine status={running ? "running" : undefined} className="text-[13px]">
          <TraceIcon>{running ? <Spinner className="size-3.5 motion-reduce:animate-none" /> : <Outcome className="size-3.5" />}</TraceIcon>
          <TraceTitle>{summary}</TraceTitle>
          {/* The space is for screen readers, which run the two together without it. */}
          {running && steps.length > 1 && <>{" "}<span className="shrink-0 tabular-nums">· step {steps.length}</span></>}
          {failed && <>{" "}<span className="shrink-0">· {failed}</span></>}
        </TraceLine>
      </TraceCollapsibleTrigger>
      <TraceCollapsibleContent className="flex flex-col gap-2 py-0.5">
        {steps.map((step) => <ToolCallPart key={step.toolExecutionId} part={step} />)}
      </TraceCollapsibleContent>
    </TraceCollapsible>
  );
}
