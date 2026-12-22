import { useBotWaits, type ActiveRun } from "@/data/store";
import type { Bot } from "@/data/types";
import { notedWait } from "@/lib/local-waits";
import { useWait } from "./use-wait";
import { WaitIcon } from "./wait-icon";

/** On a bot's page: what it waits for now and when it carries on (ADR 0040), once however many chats wait for the same. */
export function BotWaits({ bot }: { bot: Bot }) {
  const waits = useBotWaits(bot.id);
  const different = waits.filter((run, i) => waits.findIndex((other) => other === run || isSameWait(other, run)) === i);
  return different.map((run) => <BotWait key={run.id} run={run} />);
}

function BotWait({ run }: { run: ActiveRun }) {
  const { title, next, reason } = useWait(run, true);
  return (
    <p className="flex gap-2 text-sm text-pretty">
      <WaitIcon reason={reason} />
      <span className="min-w-0">
        {title} <span className="text-muted-foreground">{next}</span>
      </span>
    </p>
  );
}

/** The same plan's limit, or the same computer. An answer or a teammate is each chat's own. */
function isSameWait({ localTurn: a }: ActiveRun, { localTurn: b }: ActiveRun): boolean {
  const reason = notedWait(a);
  if (!reason || reason !== notedWait(b) || a?.waitingReason !== b?.waitingReason) return false;
  return reason === "limit" ? a?.agent === b?.agent && a?.resumeAt === b?.resumeAt && a?.requesterId === b?.requesterId : a?.desktopName === b?.desktopName;
}
