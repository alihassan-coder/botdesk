"use client";

import { useCallback, useRef } from "react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { actions } from "@/data/store";
import { nothingNew } from "@/lib/away";
import { cn } from "@/lib/utils";
import { AwayCard } from "./away-card";
import { useAwayReport, useLoadAwayReport } from "./use-away-report";
import { useSeen } from "./use-seen";
import { useSettling } from "./use-settling";

const markSeen = () => void actions.markAwaySeen();

/**
 * "While you were away", at the top of Home: what your bots really did since you were last here, what
 * needs you and what didn't work. It comes from the records of their tools, never from what a bot
 * says. When nothing happened it's one quiet line, and nothing at all on your first visit.
 * `compact` (phones) folds its lists sooner, so your chats stay within reach.
 */
export function AwayReport({ className, compact = false }: { className?: string; compact?: boolean }) {
  const away = useAwayReport();
  const box = useRef<HTMLDivElement>(null);
  useLoadAwayReport();
  useSeen(box, away.report?.until ?? null, markSeen);

  const settling = useSettling(away.status === "loading" && !away.report);

  if (!away.report) return away.status === "error" ? <CouldNotLoad className={className} /> : <Loading className={className} />;
  const { report, counts, size } = away;
  // You just decided the last thing that needed you: its card stays, and says so, until you put it away.
  const decided = size === "nothing" && report.approvalIds.length > 0 && report.since !== report.until;
  if (size === "nothing" && report.firstVisit) return null;
  return (
    <div ref={box} className={className} inert={settling}>
      {size === "nothing" && !decided ? (
        <p className="text-sm text-muted-foreground">{nothingNew(report)}</p>
      ) : (
        <AwayCard report={report} counts={counts} folded={size === "quiet"} compact={compact} />
      )}
    </div>
  );
}

/** Holds the report's place, so what's below it doesn't jump from under your finger when it arrives. */
function Loading({ className }: { className?: string }) {
  return (
    <div role="status" aria-label="Loading what happened while you were away" className={className}>
      <Skeleton className="h-48 w-full rounded-2xl" />
    </div>
  );
}

function CouldNotLoad({ className }: { className?: string }) {
  const retry = useCallback(() => void actions.loadAway({ force: true }), []);
  return (
    <p className={cn("text-sm text-muted-foreground", className)}>
      Couldn&apos;t load what happened while you were away.{" "}
      <Button variant="link" className="h-auto p-0 text-foreground underline" onClick={retry}>
        Try again
      </Button>
    </p>
  );
}
