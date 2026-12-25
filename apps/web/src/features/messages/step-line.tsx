import { Ban, Check, CircleHelp, X } from "lucide-react";
import { Spinner } from "@/components/ui/spinner";
import { TraceIcon, TraceLine, TraceTitle } from "@/components/ui/trace";
import type { ToolCallPart } from "@/data/types";
import { stepWords } from "@/lib/tool-words";
import { useAppNames } from "./use-app-names";

const ICON: Record<ToolCallPart["status"], React.ReactNode> = {
  running: <Spinner className="size-3.5 motion-reduce:animate-none" />,
  succeeded: <Check className="size-3.5" />,
  failed: <X className="size-3.5" />,
  denied: <Ban className="size-3.5" />,
  // It failed after it may have been done (say, Gmail's answer was lost): a person checks.
  unknown: <CircleHelp className="size-3.5 text-destructive" />,
};

/** One thing the bot did, in a person's words: "Searched the inbox for “invoices”". Under it, why it didn't work. */
export function StepLine({ part }: { part: ToolCallPart }) {
  const apps = useAppNames([part]);
  return (
    <div role={part.status === "running" ? "status" : undefined} className="flex max-w-[560px] min-w-0 flex-col gap-0.5">
      <TraceLine status={part.status === "running" ? "running" : undefined} className="text-[13px]">
        <TraceIcon>{ICON[part.status]}</TraceIcon>
        <TraceTitle className="whitespace-normal">{stepWords(part, apps)}</TraceTitle>
      </TraceLine>
      {part.error && part.status !== "succeeded" && <p className="pl-6 text-xs text-pretty text-muted-foreground">{part.error}</p>}
    </div>
  );
}
