import { useBot, useThread } from "@/data/store";
import { useIsWaking } from "./use-is-waking";

/**
 * Your message is saved and the server is waking up for it (ADR 0061), which takes some seconds. It looks like
 * a bot that's thinking (`ThinkingIndicator`), which is what comes next.
 */
export function WakingLine({ threadId }: { threadId: string }) {
  const bot = useBot(useThread(threadId)?.botId);
  if (!useIsWaking(threadId)) return null;
  return (
    <div
      role="status"
      aria-label={`${bot?.name ?? "The bot"} is waking up`}
      className="flex h-8 w-fit items-center gap-2.5 pl-1 transition-[opacity,translate] duration-300 ease-out starting:translate-y-1 starting:opacity-0"
    >
      <span className="thinking-orb" aria-hidden />
      <span className="thinking-shimmer text-sm font-medium" aria-hidden>
        Waking up…
      </span>
    </div>
  );
}
