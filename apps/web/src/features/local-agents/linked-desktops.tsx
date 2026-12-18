import { Laptop } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { TimeAgo } from "@/components/time-ago";
import { actions, useDesktops } from "@/data/store";
import type { Desktop } from "@/data/types";
import { cn } from "@/lib/utils";
import { RenameDesktopDialog } from "./rename-desktop-dialog";
import { UnlinkDesktopButton } from "./unlink-desktop-button";

/**
 * Your linked computers, each with whether it's online and which tools are ready there, to rename or
 * unlink. `except` leaves out this computer, which has its own card in the desktop app.
 */
export function LinkedDesktops({ except, empty }: { except?: string | null; empty: string }) {
  const desktops = useDesktops();
  const shown = desktops.items.filter((d) => d.id !== except);

  if (desktops.status === "loading" && desktops.items.length === 0) {
    return <Skeleton className="h-16 rounded-2xl" aria-label="Loading your computers" />;
  }
  if (desktops.status === "error") {
    return (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-4 text-sm">
        Couldn&apos;t load your computers.
        <Button size="sm" variant="outline" onClick={() => void actions.loadDesktops({ force: true })}>Try again</Button>
      </div>
    );
  }
  if (shown.length === 0) return <p className="text-sm text-pretty text-muted-foreground">{empty}</p>;
  return (
    <ul className="flex flex-col divide-y rounded-2xl border" aria-label="Your computers">
      {shown.map((desktop) => (
        <DesktopRow key={desktop.id} desktop={desktop} />
      ))}
    </ul>
  );
}

function DesktopRow({ desktop }: { desktop: Desktop }) {
  const ready = desktop.agents.filter((a) => a.status === "ready").map((a) => a.name);
  return (
    <li className="flex flex-wrap items-center gap-3 p-4">
      <span className="grid size-9 shrink-0 place-items-center rounded-[10px] bg-muted text-muted-foreground">
        <Laptop className="size-4.5" aria-hidden />
      </span>
      <div className="min-w-0 flex-1 basis-40">
        <p className="flex items-center gap-1 font-medium">
          <span className="truncate">{desktop.name}</span>
          <RenameDesktopDialog desktop={desktop} />
        </p>
        <p className="flex flex-wrap items-center gap-x-1.5 text-sm text-muted-foreground">
          <OnlineState desktop={desktop} />
          {ready.length > 0 && <span>· {ready.join(", ")}</span>}
        </p>
      </div>
      <UnlinkDesktopButton desktopId={desktop.id} name={desktop.name} />
    </li>
  );
}

/** "Online", or "Offline · last seen 3h". */
export function OnlineState({ desktop }: { desktop: Pick<Desktop, "online" | "lastSeenAt"> }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={cn("size-2 rounded-full", desktop.online ? "bg-success" : "bg-muted-foreground/40")} aria-hidden />
      {desktop.online ? "Online" : "Offline"}
      {!desktop.online && desktop.lastSeenAt && (
        <span>
          · last seen <TimeAgo iso={desktop.lastSeenAt} />
        </span>
      )}
    </span>
  );
}
