import { Undo2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { ClockTime, Day } from "@/components/time-ago";
import { Button } from "@/components/ui/button";
import { actions, useCurrentUser } from "@/data/store";
import type { Undoable } from "@/data/types";
import { undoToast } from "@/lib/undo";
import { cn } from "@/lib/utils";

/**
 * Takes back what a bot did (ADR 0051): one click, no question, because an undo loses nothing (a draft goes to
 * the Trash, a file's old version comes back). `what` names it for a screen reader: "Undo: Draft saved for Sara".
 * `quiet`: among many other lines, where it shouldn't call out.
 */
export function UndoButton({ thing, what, quiet }: { thing: Undoable; what: string; quiet?: boolean }) {
  const [busy, setBusy] = useState(false);
  const ids = thing.undo?.actionIds ?? [];
  if (ids.length === 0) return null;

  const undo = async () => {
    setBusy(true);
    const result = await actions.undo(ids);
    setBusy(false);
    if (!result.ok) return void toast.error(result.error);
    const { ok, text } = undoToast(result.answer);
    if (ok) toast.success(text);
    else toast.error(text);
  };
  const label = ids.length > 1 ? `Undo all ${ids.length}` : "Undo";
  return (
    <Button variant={quiet ? "ghost" : "outline"} size={quiet ? "xs" : "sm"} className={quiet ? "text-muted-foreground" : "max-sm:h-11"} disabled={busy} aria-label={`${label}: ${what}`} onClick={() => void undo()}>
      <Undo2 aria-hidden /> {label}
    </Button>
  );
}

/** "Undone by Omar today, 11:32 AM." and why some of it stays. */
export function UndoneLine({ undone, count, className }: { undone: NonNullable<Undoable["undone"]>; count: number; className?: string }) {
  const me = useCurrentUser();
  return (
    <p className={cn("text-pretty wrap-anywhere text-muted-foreground", className)}>
      {undone.count > 0 && (
        <>
          {undone.count < count && `${undone.count} of ${count} `}
          {undone.count < count ? "undone" : "Undone"} by {undone.by.id === me?.id ? "you" : undone.by.name} <Day iso={undone.at} prefix="on" />, <ClockTime iso={undone.at} />.{" "}
        </>
      )}
      {undone.detail}
    </p>
  );
}
