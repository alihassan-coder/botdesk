import { useBot, useBots, useRequester, useWaitedOnBots, type ActiveRun } from "@/data/store";
import { useNow } from "@/hooks/use-now";
import { waitOf, waitingWords } from "@/lib/local-waits";

/** A waiting run as its reader sees it now: what it waits for, in words that follow the clock, and whether it's yours. */
export function useWait(run: ActiveRun, hasWork: boolean) {
  const turn = run.localTurn!;
  const bot = useBot(run.botId);
  const bots = useBots();
  const waitedOn = useWaitedOnBots(run);
  const who = useRequester({ threadId: run.threadId, requesterId: turn.requesterId, triggerMessageId: run.triggerMessageId });
  const teammates = waitedOn.flatMap((id) => bots.find((b) => b.id === id)?.handle ?? []);
  const words = waitingWords(turn, { who, handle: bot?.handle, now: useNow(), hasWork, teammates });
  return { ...words, turn, bot, isYours: who.isYou, reason: waitOf(turn) ?? ("offline" as const) };
}
