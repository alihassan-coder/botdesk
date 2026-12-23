import { Children, useId, useState } from "react";
import { Button } from "@/components/ui/button";

/**
 * One group of the report ("Done"): past `foldAt` rows, the rest wait behind "Show 12 more". `total` can be more than the rows there are: the
 * API sends the newest ones, and the last line says how many more there were.
 */
export function AwayGroup({ title, total, foldAt = 4, children }: { title: string; total: number; foldAt?: number; children: React.ReactNode }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const rows = Children.toArray(children);
  if (rows.length === 0) return null;
  // Never fold away a single row: "Show 1 more" takes the same room as the row.
  const folds = rows.length > foldAt + 1;
  const shown = folds && !open ? rows.slice(0, foldAt) : rows;
  const unlisted = total - rows.length;

  return (
    <section aria-labelledby={id} className="flex flex-col gap-2">
      <h3 id={id} className="text-sm font-medium text-muted-foreground">{title}</h3>
      <ul id={`${id}-rows`} className="flex flex-col gap-3">{shown}</ul>
      {folds && (
        <Button variant="ghost" size="sm" className="-ml-2.5 w-fit text-muted-foreground" aria-expanded={open} aria-controls={`${id}-rows`} onClick={() => setOpen(!open)}>
          {open ? "Show less" : `Show ${rows.length - foldAt} more`}
        </Button>
      )}
      {(open || !folds) && unlisted > 0 && <p className="text-xs text-muted-foreground">The {rows.length} newest are here. {unlisted} more are in their chats.</p>}
    </section>
  );
}
