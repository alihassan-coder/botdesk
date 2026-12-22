import { Hourglass, Laptop } from "lucide-react";
import { useBotWaits, useRequester, type ActiveRun } from "@/data/store";
import type { Bot } from "@/data/types";
import { useNow } from "@/hooks/use-now";
import { waitOf, waitingWords } from "@/lib/local-waits";

/** On a bot's page: what it waits for now and when it carries on (ADR 0040), once however many chats wait for the same. */
export function BotWaits({ bot }: { bot: Bot }) {
  const waits = useBotWaits(bot.id);
  const different = waits.filter((run, i) => waits.findIndex((other) => sameWait(other, run)) === i);
  return different.map((run) => <BotWait key={run.id} bot={bot} run={run} />);
}

function BotWait({ bot, run }: { bot: Bot; run: ActiveRun }) {
  const turn = run.localTurn!;
  const { whose } = useRequester({ threadId: run.threadId, requesterId: turn.requesterId, triggerMessageId: run.triggerMessageId });
  const { title, next } = waitingWords(turn, { whose, handle: bot.handle, now: useNow(), hasWork: true });
  const Icon = waitOf(turn) === "limit" ? Hourglass : Laptop;
  return (
    <p className="flex gap-2 text-sm text-pretty">
      <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
      <span className="min-w-0">
        {title} <span className="text-muted-foreground">{next}</span>
      </span>
    </p>
  );
}

function sameWait({ localTurn: a }: ActiveRun, { localTurn: b }: ActiveRun): boolean {
  if (waitOf(a) !== waitOf(b)) return false;
  return waitOf(a) === "limit" ? a?.agent === b?.agent && a?.resumeAt === b?.resumeAt : a?.desktopName === b?.desktopName;
}
