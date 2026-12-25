"use client";

import Link from "next/link";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useIsDemo, useRoutines, useRoutinesLoading } from "@/data/store";
import { WaitingFollowUps } from "@/features/follow-ups/waiting-follow-ups";
import { PageHeader } from "@/features/shell/page-header";
import { RoutineCard } from "./routine-card";
import { useFreshRoutines } from "./use-fresh-routines";

/** /routines — jobs your bots repeat on a schedule. Switch them on and off, run them now, see how they went. The follow-ups that wait are below them. */
export function RoutinesScreen() {
  useFreshRoutines();
  const routines = useRoutines();
  const loading = useRoutinesLoading();
  const isDemo = useIsDemo();
  const active = routines.filter((r) => r.enabled).length;

  return (
    <div className="flex h-full flex-col">
      <PageHeader title="Routines">
        <Button asChild size="sm">
          <Link href="/routines/new">
            <Plus /> New routine
          </Link>
        </Button>
      </PageHeader>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-3xl flex-col gap-6 p-4 md:p-8">
          <div>
            <h2 className="text-2xl font-semibold tracking-tight">Routines</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              {active} of {routines.length} running.{" "}
              {isDemo
                ? "Ask a bot for one in your chat, or write it here."
                : "Each run happens in its creator's chat with the bot, and still asks before anything risky."}
            </p>
          </div>
          {loading && routines.length === 0 ? (
            <Skeleton className="h-36 rounded-2xl" aria-label="Loading routines" />
          ) : routines.length === 0 ? (
            <p className="rounded-2xl border border-dashed p-6 text-center text-sm text-muted-foreground">
              No routines yet. Create one with New routine: a bot, what to do, and when.
            </p>
          ) : (
            routines.map((r) => <RoutineCard key={r.id} routine={r} />)
          )}
          <WaitingFollowUps />
        </div>
      </div>
    </div>
  );
}
