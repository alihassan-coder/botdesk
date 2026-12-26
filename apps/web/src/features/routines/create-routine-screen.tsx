"use client";

import { useEffect } from "react";
import { actions, useIsOfferGone, useOffer, useRoutine, useRoutinesLoading } from "@/data/store";
import { PageHeader } from "@/features/shell/page-header";
import { RoutineForm, type RoutinePrefill } from "./routine-form";

/** /routines/new — a job a bot repeats: who runs it, what to do and when. `/routine` in a chat fills in the first two. */
export function CreateRoutineScreen({ prefill }: { prefill?: RoutinePrefill }) {
  return (
    <div className="flex h-full flex-col">
      <PageHeader title="New routine" />
      <div className="flex-1 overflow-y-auto">
        <RoutineForm prefill={prefill} />
      </div>
    </div>
  );
}

/** /routines/new?offer=…&chat=… — "Change it first" on a bot's offer (ADR 0065): its routine, filled in. Saving it is your yes. */
export function RoutineFromOfferScreen({ offerId, threadId }: { offerId: string; threadId: string }) {
  const offer = useOffer(offerId);
  const isGone = useIsOfferGone(offerId, threadId);
  useEffect(() => void actions.loadOffers(threadId), [threadId]);
  return (
    <div className="flex h-full flex-col">
      <PageHeader title="New routine" />
      <div className="flex-1 overflow-y-auto">
        {offer && offer.status !== "accepted" ? (
          <RoutineForm key={offer.id} offer={offer} backTo={`/chat/${encodeURIComponent(threadId)}`} />
        ) : (
          <p className="p-8 text-center text-sm text-muted-foreground">
            {offer ? "You already said yes to this. Its routine is under Routines." : isGone ? "This offer isn't there any more." : "Loading…"}
          </p>
        )}
      </div>
    </div>
  );
}

/** /routines/[routineId]/edit — the same form, filled in. */
export function EditRoutineScreen({ routineId }: { routineId: string }) {
  const routine = useRoutine(routineId);
  const loading = useRoutinesLoading();
  return (
    <div className="flex h-full flex-col">
      <PageHeader title="Edit routine" />
      <div className="flex-1 overflow-y-auto">
        {routine ? (
          // Keyed by id: the form's fields start from this routine.
          <RoutineForm key={routine.id} routine={routine} />
        ) : (
          <p className="p-8 text-center text-sm text-muted-foreground">{loading ? "Loading…" : "This routine doesn't exist."}</p>
        )}
      </div>
    </div>
  );
}
