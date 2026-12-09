import { Minus, Square, X } from "lucide-react";
import { BotdeskMark } from "@/features/shell/logo";
import type { DetectedSystem } from "@/lib/detect-system";

/**
 * The window's title bar as the visitor's own system draws the desktop app's: traffic lights on a
 * Mac, the three buttons on the right on Windows, a round close button on Linux. Before the browser
 * says which system it is (and on a phone) it shows the title alone.
 */
export function TitleBar({ system }: { system: DetectedSystem | undefined }) {
  if (system === "windows") {
    return (
      <div className="flex h-8 shrink-0 items-center border-b bg-sidebar pl-3 text-[12px]">
        <BotdeskMark className="size-3.5" />
        <span className="ml-2 flex-1">BotDesk</span>
        {[Minus, Square, X].map((Icon, i) => (
          <span key={i} className="grid h-8 w-11 place-items-center">
            <Icon className={i === 1 ? "size-[9px]" : "size-3"} strokeWidth={1.25} />
          </span>
        ))}
      </div>
    );
  }
  return (
    <div className="relative flex h-9 shrink-0 items-center justify-center border-b bg-sidebar text-[12.5px] font-semibold text-muted-foreground">
      {system === "mac" && (
        <span className="absolute left-3.5 flex gap-2">
          <span className="size-3 rounded-full bg-[#ff5f57] ring-1 ring-black/10 ring-inset" />
          <span className="size-3 rounded-full bg-[#febc2e] ring-1 ring-black/10 ring-inset" />
          <span className="size-3 rounded-full bg-[#28c840] ring-1 ring-black/10 ring-inset" />
        </span>
      )}
      BotDesk
      {system === "linux" && (
        <span className="absolute right-2.5 grid size-5 place-items-center rounded-full bg-muted text-foreground">
          <X className="size-3" strokeWidth={2} />
        </span>
      )}
    </div>
  );
}
