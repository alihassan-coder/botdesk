import { Laptop } from "lucide-react";
import { LocalAgentLogo } from "@/components/local-agent-logo";
import { useReplyLocalTurn } from "@/data/store";
import type { LocalTurn } from "@/data/types";
import { useSeconds } from "@/hooks/use-seconds";
import { formatElapsed } from "@/lib/local-agents";
import { waitOf } from "@/lib/local-waits";

/**
 * Next to a bot's working indicator while its run waits for a member's desktop (ADR 0033):
 * "Waiting for Ali's PC… · 0:08", then "Working in Claude Code on Ali's PC · 1:12" with the tool's
 * last status under it. Nothing when the reply isn't waiting for a computer, or when it waits longer
 * than a moment: `LocalTurnWait` says that (ADR 0040).
 */
export function LocalTurnChip({ messageId }: { messageId: string }) {
  const turn = useReplyLocalTurn(messageId);
  if (turn === undefined || (turn && waitOf(turn))) return null;
  const working = turn?.state === "working";
  const label = !turn ? "Waiting for a computer" : working ? `Working in ${turn.agentName} on ${turn.desktopName}` : `Waiting for ${turn.desktopName}`;

  return (
    <div role="status" aria-label={label} className="flex min-w-0 flex-col gap-0.5 transition-opacity duration-200 ease-out starting:opacity-0">
      <p className="flex w-fit max-w-full items-center gap-1.5 rounded-full border bg-card px-2.5 py-1 text-xs text-muted-foreground">
        {!working && <Laptop className="size-3.5 shrink-0" aria-hidden />}
        <span className="truncate">
          {working ? (
            <>
              Working in{" "}
              <span className="font-medium text-foreground">
                <LocalAgentLogo agent={turn.agent} className="inline-block size-3.5 align-[-0.2em]" /> {turn.agentName}
              </span>{" "}
              on {turn.desktopName}
            </>
          ) : (
            `${label}…`
          )}
        </span>
        {/* Working: since the desktop took it. Queued: how long it's been waiting. No known time, no clock. */}
        {working ? turn.startedAt && <Elapsed since={turn.startedAt} /> : turn?.waitingSince && <Elapsed since={turn.waitingSince} />}
      </p>
      {working && turn.detail && <p className="truncate pl-2.5 text-xs text-muted-foreground">{turn.detail}</p>}
    </div>
  );
}

function Elapsed({ since }: { since: NonNullable<LocalTurn["startedAt"]> }) {
  const now = useSeconds();
  if (now === null) return null;
  // The leading space is for copied text; in the flex row it takes no room. Hidden from screen readers:
  // the chip is a status, and a clock in it would have them read it out again every second.
  return <span aria-hidden className="shrink-0 tabular-nums"> · {formatElapsed(now - Date.parse(since))}</span>;
}
