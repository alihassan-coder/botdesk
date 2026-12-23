import { Undo2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { ClockTime, Day } from "@/components/time-ago";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { actions, useCurrentUser } from "@/data/store";
import type { Undoable } from "@/data/types";
import { fileNameOf } from "@/lib/attachments";
import { undoToast } from "@/lib/undo";
import { cn } from "@/lib/utils";

/**
 * Takes back what a bot did (ADR 0051): one click, no question, because an undo loses nothing (a draft goes to
 * the Trash, a file's old version comes back). It asks first when a file the bot made would go away: nobody can
 * open that any more. `what` names it for a screen reader: "Undo: Draft saved for Sara". `quiet`: among many
 * other lines, where it shouldn't call out. `onDone`: something came of it, so the row's sentence has changed.
 */
export function UndoButton({ thing, what, quiet, onDone }: { thing: Undoable; what: string; quiet?: boolean; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const ids = thing.undo?.actionIds ?? [];
  const removes = thing.undo?.removes ?? [];
  if (ids.length === 0) return null;

  const undo = async () => {
    if (busy) return;
    setBusy(true);
    const result = await actions.undo(ids);
    setBusy(false);
    if (!result.ok) return void toast.error(result.error);
    if (result.answer.at) onDone();
    const { ok, text } = undoToast(result.answer);
    if (ok) toast.success(text);
    else toast.error(text);
  };
  const label = ids.length > 1 ? `Undo all ${ids.length}` : "Undo";
  const button = (
    // `aria-disabled`, not `disabled`: that would drop the keyboard's place while it works.
    <Button variant={quiet ? "ghost" : "outline"} size={quiet ? "xs" : "sm"} className={cn("aria-disabled:opacity-50 max-sm:h-11", quiet && "text-muted-foreground")} aria-disabled={busy} aria-label={`${label}: ${what}`} onClick={removes.length === 0 ? () => void undo() : undefined}>
      <Undo2 aria-hidden /> {label}
    </Button>
  );
  if (removes.length === 0) return button;
  const one = removes.length === 1;
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>{button}</AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle className="wrap-anywhere">Remove {one ? fileNameOf(removes[0]) : `${removes.length} files`}?</AlertDialogTitle>
          <AlertDialogDescription className="wrap-anywhere">
            {one ? "The bot made this file" : `The bot made these files (${removes.map(fileNameOf).join(", ")})`}, so undoing it removes {one ? "it" : "them"}. Nobody can open {one ? "it" : "them"} after that.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep {one ? "it" : "them"}</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={() => void undo()}>Remove</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/**
 * "Undone by Omar today, 11:32 AM." and why some of it stays. `focused`: you did it just now, so this takes the
 * keyboard's place from the button that's gone.
 */
export function UndoneLine({ undone, count, focused, className }: { undone: NonNullable<Undoable["undone"]>; count: number; focused: boolean; className?: string }) {
  const me = useCurrentUser();
  const line = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (focused) line.current?.focus();
  }, [focused]);
  return (
    <p ref={line} tabIndex={-1} className={cn("text-pretty wrap-anywhere text-muted-foreground outline-none", className)}>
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
