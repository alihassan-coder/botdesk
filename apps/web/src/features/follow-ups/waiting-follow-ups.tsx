import { useEffect } from "react";
import { actions, useOrg, useWaitingFollowUps } from "@/data/store";
import { FollowUpCard } from "./follow-up-card";

/** The waiting follow-ups, soonest first, fresh each time the list opens: every chat's, or one bot's. */
export function useFreshFollowUps(botId?: string) {
  const orgId = useOrg().id;
  useEffect(() => void actions.loadFollowUps(), [orgId]);
  return useWaitingFollowUps(botId);
}

/** On the Routines page: the times at which bots come back once, beside what they repeat (ADR 0054). */
export function WaitingFollowUps() {
  const followUps = useFreshFollowUps();
  return (
    <section aria-labelledby="follow-ups" className="flex flex-col gap-3">
      <div>
        <h2 id="follow-ups" className="text-lg font-semibold tracking-tight">Follow-ups</h2>
        <p className="mt-1 text-sm text-pretty text-muted-foreground">
          {followUps.length > 0
            ? "The bots that come back to a chat by themselves, and when."
            : "None waiting. Ask a bot to “check on Thursday whether Sara replied” and it comes back by itself."}
        </p>
      </div>
      {followUps.map((followUp) => <FollowUpCard key={followUp.id} followUp={followUp} inList />)}
    </section>
  );
}
