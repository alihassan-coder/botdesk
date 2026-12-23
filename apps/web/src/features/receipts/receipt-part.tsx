import { Check, ChevronRight, Minus, RotateCw, TriangleAlert, Undo2, X, type LucideIcon } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { actions, useBot } from "@/data/store";
import type { Message, ReceiptPart as ReceiptPartData, ReceiptRow, ReceiptState } from "@/data/types";
import { isAllUndone } from "@/lib/undo";
import { cn } from "@/lib/utils";
import { MayTheyCheck } from "./may-they-check";
import { receiptLine } from "./receipt-line";
import { UndoButton, UndoneLine } from "./undo-actions";

const LOOK: Record<ReceiptState, { icon: LucideIcon; color: string; says: string }> = {
  not_done: { icon: X, color: "text-working", says: "Not done: " },
  not_confirmed: { icon: TriangleAlert, color: "text-working", says: "Not confirmed: " },
  fixed: { icon: RotateCw, color: "", says: "Fixed: " },
  confirmed: { icon: Check, color: "text-success", says: "Confirmed: " },
  unchecked: { icon: Minus, color: "text-muted-foreground", says: "Can't be checked: " },
};
const UNDONE = { icon: Undo2, color: "text-muted-foreground", says: "Undone: " };

/** A person should see these without opening anything: the answer may say something else. */
const LOOK_AT: ReceiptState[] = ["not_done", "not_confirmed"];

/**
 * What the bot did and how BotDesk knows (ADR 0041), as one quiet line that opens in place. It starts
 * open only when there's something to look at.
 */
export function ReceiptPart({ part, message }: { part: ReceiptPartData; message: Message }) {
  return (
    <>
      <Receipt part={part} message={message} />
      {part.offer && <MayTheyCheck offer={part.offer} message={message} />}
    </>
  );
}

function Receipt({ part, message }: { part: ReceiptPartData; message: Message }) {
  const line = receiptLine(part);
  if (!line) return null;
  if (part.rows.length === 0 && !part.note) return <p className="text-xs text-pretty text-muted-foreground">{line}</p>;
  return (
    <Collapsible defaultOpen={part.disagreement || part.rows.some((row) => LOOK_AT.includes(row.state) && !isAllUndone(row, row.count))}>
      <CollapsibleTrigger className="group flex min-h-11 items-center gap-1 rounded-sm text-left text-xs text-pretty text-muted-foreground hover:text-foreground sm:min-h-6">
        <ChevronRight className="size-3.5 shrink-0 transition-transform duration-150 group-data-[state=open]:rotate-90 motion-reduce:transition-none" aria-hidden />
        {line}
      </CollapsibleTrigger>
      <CollapsibleContent className="overflow-hidden duration-150 data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down motion-reduce:animate-none">
        {part.rows.length > 0 && (
          <ul className="flex flex-col gap-2.5 pt-1.5 pb-1 text-sm" aria-label="What was done and how it was checked">
            {part.rows.map((row, index) => <Row key={index} row={row} message={message} />)}
          </ul>
        )}
        {part.note && <p className="pt-1 pb-1 text-xs text-pretty text-muted-foreground">{part.note}</p>}
      </CollapsibleContent>
    </Collapsible>
  );
}

function Row({ row, message }: { row: ReceiptRow; message: Message }) {
  const [undidIt, setUndidIt] = useState(false);
  const gone = isAllUndone(row, row.count);
  const { icon: Icon, color, says } = gone ? UNDONE : LOOK[row.state];
  const isLink = !gone && row.link?.startsWith("https://"); // what's undone isn't there any more
  return (
    <li className="flex items-start gap-2">
      <Icon className={cn("mt-0.5 size-4 shrink-0", color)} aria-hidden />
      <div className="min-w-0">
        <p className={cn("font-medium wrap-anywhere", gone && "text-muted-foreground line-through")}>
          {/* The icon says it to the eye; this says it to a screen reader. */}
          <span className="sr-only">{says}</span>
          {isLink ? (
            <a href={row.link!} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">{row.title}</a>
          ) : row.title}
        </p>
        {!gone && <p className="text-pretty wrap-anywhere text-muted-foreground">{row.detail}</p>}
        {row.undone && <UndoneLine undone={row.undone} count={row.count} focused={undidIt} />}
        {(row.undo || row.ask) && (
          <div className="mt-1.5 flex flex-wrap gap-2 empty:hidden">
            {row.ask && !gone && <AskToFix ask={row.ask} message={message} />}
            <UndoButton thing={row} what={row.title} onDone={() => setUndidIt(true)} />
          </div>
        )}
      </div>
    </li>
  );
}

/** A local agent's work isn't sent back by itself (it runs on someone's own plan): a person asks. */
function AskToFix({ ask, message }: { ask: string; message: Message }) {
  const bot = useBot(message.author.id);
  const [asked, setAsked] = useState(false);
  if (!bot) return null;
  return (
    <Button
      variant="outline"
      size="sm"
      className="max-sm:h-11"
      disabled={asked}
      onClick={() => {
        setAsked(true);
        actions.sendMessage(message.threadId, `@${bot.handle} ${ask}`);
      }}
    >
      {asked ? `Asked @${bot.handle}` : `Ask @${bot.handle} to fix it`}
    </Button>
  );
}
