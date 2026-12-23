import { CircleCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import type { Desktop } from "@/data/types";

/** The moment it links: which of its tools your bots can use, or what's still to do there. */
export function ComputerLinked({ desktop, onDone }: { desktop: Desktop; onDone: () => void }) {
  const ready = desktop.agents.filter((agent) => agent.status === "ready").map((agent) => agent.name);
  return (
    <>
      <DialogHeader className="pr-8">
        <DialogTitle className="flex items-center gap-2">
          <CircleCheck className="size-5 shrink-0 text-success" aria-hidden />
          <span className="min-w-0 wrap-break-word">{desktop.name} is linked</span>
        </DialogTitle>
        <DialogDescription aria-live="polite">
          {desktop.agents.length === 0 && "Checking its tools…"}
          {ready.length > 0 &&
            `${new Intl.ListFormat("en").format(ready)} ${ready.length === 1 ? "is" : "are"} ready there. Bots that use ${ready.length === 1 ? "it" : "them"} work there as long as BotDesk runs on it, also while your laptop is closed. The terminal there says whether it started.`}
          {desktop.agents.length > 0 && ready.length === 0 && "No tool is ready there yet. Sign in to Claude Code, Codex or OpenCode on that computer; it's checked again every 10 minutes."}
        </DialogDescription>
      </DialogHeader>
      <DialogFooter>
        <Button onClick={onDone}>Done</Button>
      </DialogFooter>
    </>
  );
}
