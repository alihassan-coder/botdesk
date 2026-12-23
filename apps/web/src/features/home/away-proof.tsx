import { useState } from "react";
import { Check, FileText, Undo2, X } from "lucide-react";
import { useFileUrl } from "@/data/store";
import type { AwayAction, AwayItem } from "@/data/types";
import { UndoButton, UndoneLine } from "@/features/receipts/undo-actions";
import { fileNameOf } from "@/lib/attachments";
import { isAllUndone } from "@/lib/undo";
import { cn } from "@/lib/utils";

const TASK_STATUS = { queued: "not started yet", working: "still working", done: "done", failed: "failed", cancelled: "stopped" } as const;

/**
 * What didn't happen, then what a finished job has to show for itself. A check mark stands only beside
 * something a tool really did; what the bot just looked at is a plain line. A job that failed shows what it
 * did before that, or you'd ask again and it would happen twice.
 */
export function AwayProof({ item }: { item: AwayItem }) {
  const did = item.actions.filter((a) => !a.looked);
  const looked = item.actions.filter((a) => a.looked);
  return (
    <>
      {item.problems.length > 0 && (
        <ul aria-label="What didn't happen" className="flex flex-col gap-0.5 text-sm">
          {item.problems.map((problem) => (
            <li key={problem} className="flex items-start gap-1.5">
              <X className="mt-1 size-3.5 shrink-0 text-destructive" aria-hidden />
              <span className="min-w-0 wrap-anywhere">{problem}</span>
            </li>
          ))}
        </ul>
      )}
      {did.length > 0 && item.outcome === "failed" && <p className="text-xs text-muted-foreground">Before that, it did this:</p>}
      {did.length > 0 && (
        <ul aria-label="What it did" className="flex flex-col gap-0.5 text-sm">
          {did.map((action) => <Did key={action.text} action={action} />)}
        </ul>
      )}
      {item.files.length > 0 && (
        <ul aria-label="Files it saved" className="flex flex-wrap gap-1.5">
          {item.files.map((file) => <li key={file.id} className="min-w-0"><FileLink file={file} /></li>)}
        </ul>
      )}
      {item.tasks.map((task) => (
        <p key={task.id} className="text-xs text-muted-foreground wrap-anywhere">
          Handed to {task.botName}: {task.task} ({TASK_STATUS[task.status]})
        </p>
      ))}
      {looked.length > 0 && <p className="text-xs text-muted-foreground">{looked.map((a) => a.text).join(", ")}</p>}
    </>
  );
}

/** One thing it did, with its way back while there is one. */
function Did({ action }: { action: AwayAction }) {
  const [undidIt, setUndidIt] = useState(false);
  const gone = isAllUndone(action, action.count);
  const Icon = gone ? Undo2 : Check;
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1">
      {/* The mark belongs to the words: on a phone the button makes the row taller than they are. */}
      <span className="flex min-w-0 items-start gap-1.5">
        <Icon className={cn("mt-1 size-3.5 shrink-0", gone ? "text-muted-foreground" : "text-success")} aria-hidden />
        <span className={cn("min-w-0 wrap-anywhere", gone && "text-muted-foreground line-through")}>{action.text}</span>
      </span>
      <UndoButton thing={action} what={action.text} quiet onDone={() => setUndidIt(true)} />
      {action.undone && <UndoneLine undone={action.undone} count={action.count} focused={undidIt} className="basis-full pl-5 text-xs" />}
    </li>
  );
}

function FileLink({ file }: { file: AwayItem["files"][number] }) {
  const url = useFileUrl({ fileId: file.id, botId: file.botId });
  const look = "inline-flex max-w-full items-center gap-1.5 rounded-md bg-muted px-2 py-1 text-xs font-medium";
  const label = <><FileText className="size-3.5 shrink-0 text-muted-foreground" aria-hidden /><span className="truncate">{fileNameOf(file.path)}</span></>;
  if (!url) return <span className={look}>{label}</span>;
  return <a href={url} target="_blank" rel="noreferrer" className={`${look} hover:bg-muted/70 focus-visible:ring-2 focus-visible:ring-ring/50`} title={file.path}>{label}</a>;
}
