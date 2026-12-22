import { useId, useState } from "react";
import { ChevronDown } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Spinner } from "@/components/ui/spinner";
import { actions } from "@/data/store";
import type { AwayReport } from "@/data/types";
import { awayFor, awayHeadline, type AwayCounts } from "@/lib/away";
import { cn } from "@/lib/utils";
import { AwayGroup } from "./away-group";
import { AwayItemRow } from "./away-item-row";
import { DailyEmailSwitch } from "./daily-email-switch";
import { NeedsYou } from "./needs-you";
import { NextUp } from "./next-up";

/** The report itself: the headline you read in five seconds, then what needs you, what's done, what failed, what was only answered. */
export function AwayCard({ report, counts, folded, compact }: { report: AwayReport; counts: AwayCounts; folded: boolean; compact: boolean }) {
  const titleId = useId();
  const [open, setOpen] = useState(!folded);
  // Real news opens a report that was folded. It never folds by itself: you may be reading it.
  const [wasFolded, setWasFolded] = useState(folded);
  if (folded !== wasFolded) {
    setWasFolded(folded);
    if (!folded) setOpen(true);
  }
  const headline = awayHeadline(counts);
  const done = report.done.filter((item) => item.outcome === "done");
  const answered = report.done.filter((item) => item.outcome === "answered");

  return (
    <Collapsible open={open} onOpenChange={setOpen} asChild>
      <section aria-labelledby={titleId} className="@container rounded-2xl border bg-card text-card-foreground">
        <header className="flex items-start gap-2 px-4 pt-3.5 pb-3">
          <div className="min-w-0 flex-1">
            <h2 id={titleId} className="text-base leading-6 font-semibold tracking-tight text-balance">
              {headline ? `While you were away: ${headline}` : "You're all caught up."}
            </h2>
            <p className="text-sm text-muted-foreground">
              The last {awayFor(report)}, from what your bots&apos; tools recorded.
              {report.more && " There was too much to list it all: this is the newest part."}
            </p>
          </div>
          <CollapsibleTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label={open ? "Hide the details" : "Show the details"}>
              <ChevronDown className={cn("motion-safe:transition-transform", open && "rotate-180")} />
            </Button>
          </CollapsibleTrigger>
        </header>
        <CollapsibleContent>
          <div className="flex flex-col gap-5 border-t px-4 py-4">
            <NeedsYou foldAt={compact ? 1 : 2} approvalIds={report.approvalIds} checks={report.checks} />
            <AwayGroup title="Done" foldAt={compact ? 3 : 4} total={counts.done}>
              {done.map((item) => <AwayItemRow key={item.id} item={item} />)}
            </AwayGroup>
            <AwayGroup title="Didn't work" foldAt={compact ? 2 : 4} total={counts.failed}>
              {report.failed.map((item) => <AwayItemRow key={item.id} item={item} />)}
            </AwayGroup>
            <AwayGroup title="Answered" foldAt={compact ? 2 : 4} total={counts.answered}>
              {answered.map((item) => <AwayItemRow key={item.id} item={item} />)}
            </AwayGroup>
            <NextUp items={report.nextUp} />
          </div>
          <footer className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t px-4 py-2.5">
            <GotIt />
            <DailyEmailSwitch />
          </footer>
        </CollapsibleContent>
      </section>
    </Collapsible>
  );
}

/** Puts the report away now. What still needs you stays. */
function GotIt() {
  const [saving, setSaving] = useState(false);
  async function done() {
    setSaving(true);
    const result = await actions.markAwaySeen({ done: true });
    setSaving(false);
    if (!result.ok) toast.error(result.error);
  }
  return (
    <Button variant="outline" size="sm" onClick={() => void done()} disabled={saving}>
      {saving && <Spinner />} Got it
    </Button>
  );
}
