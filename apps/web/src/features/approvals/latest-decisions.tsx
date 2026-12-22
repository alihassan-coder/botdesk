import Link from "next/link";
import { TimeAgo } from "@/components/time-ago";
import { useCurrentUser } from "@/data/store";
import type { BotTrust } from "@/data/types";
import { DECISION_ICON } from "./approval-decision";

const TOTALS = [["approved", "approved"], ["edited", "changed first"], ["denied", "denied"], ["expired", "expired"]] as const;

/** What people decided about this bot's actions: the totals in one line, then the latest, each a link to its chat. */
export function LatestDecisions({ counts, latest }: Pick<BotTrust, "counts" | "latest">) {
  const me = useCurrentUser();
  const totals = TOTALS.flatMap(([status, word]) => (counts[status] > 0 ? [`${counts[status]} ${word}`] : []));
  if (totals.length === 0) return null;

  return (
    <div className="mt-2 flex flex-col gap-1.5 text-xs text-muted-foreground">
      <p className="tabular-nums">So far: {totals.join(", ")}</p>
      {latest.length > 0 && (
        <ul aria-label="Latest decisions" className="flex flex-col">
          {latest.map((decision) => (
            <li key={decision.approvalId}>
              <Link href={`/chat/${decision.threadId}`} className="flex min-h-11 items-start gap-2 rounded-lg py-1.5 hover:text-foreground sm:min-h-0">
                <span className="mt-0.5">{DECISION_ICON[decision.status]}</span>
                <span className="min-w-0 flex-1">
                  <span className="sr-only">{decision.status === "edited" ? "Changed and approved" : decision.status}: </span>
                  <span className="line-clamp-2 break-words text-foreground">{decision.summary || decision.title}</span>
                  {decision.note && <span className="line-clamp-2 break-words">{decision.by?.id === me.id ? "You" : (decision.by?.name ?? "Someone")} said: {decision.note}</span>}
                </span>
                {decision.decidedAt && <TimeAgo iso={decision.decidedAt} className="shrink-0" />}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
