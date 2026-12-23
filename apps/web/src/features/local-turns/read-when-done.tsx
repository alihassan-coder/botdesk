import { Clock } from "lucide-react";
import { useBot, useWaitingTogether } from "@/data/store";

/**
 * Under what you wrote while a bot is on a local turn (ADR 0040): it reads all of it when that's done
 * and answers it together, so only your newest such message says so.
 */
export function ReadWhenDone({ messageId, botId }: { messageId: string; botId: string }) {
  const bot = useBot(botId);
  const together = useWaitingTogether(messageId);
  if (together === 0) return null;
  return (
    <p className="-mt-1 flex items-center gap-1 text-xs text-muted-foreground">
      <Clock aria-hidden className="size-3 shrink-0" />
      {bot ? `@${bot.handle}` : "The bot"} reads {together > 1 ? "these" : "this"} when it&apos;s done
    </p>
  );
}
