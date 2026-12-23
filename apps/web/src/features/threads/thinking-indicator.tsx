import { useEffect, useState } from "react";
import { useBot, useDefaultModel } from "@/data/store";
import { isLocalModel } from "@/lib/local-agents";

/** Most replies start well before this. After it, silence starts to look like something broke. */
const SLOW_MS = 45_000;

/**
 * Shown while a bot is thinking and hasn't written any words yet: the online light from BotDesk's
 * logo, as one ultramarine orb breathing with a soft halo, and "Thinking" with a light sweeping
 * through it. It fades in as it appears; with reduced motion the orb holds still and the word
 * stays plain (globals.css: `.thinking-orb`, `.thinking-shimmer`). When it takes long it says so, and
 * that nobody has to wait for it: the bot works on the server, not in this tab. A local agent works on
 * somebody's computer (ADR 0033), which has to stay on.
 */
export function ThinkingIndicator({ botId }: { botId: string }) {
  const bot = useBot(botId);
  const defaultModelId = useDefaultModel()?.id;
  const onComputer = isLocalModel(bot?.modelId || defaultModelId);
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_MS);
    return () => clearTimeout(timer);
  }, []);

  return (
    <div className="flex flex-col">
      <div
        role="status"
        aria-label={`${bot?.name ?? "The bot"} is thinking`}
        className="flex h-8 w-fit items-center gap-2.5 pl-1 transition-[opacity,translate] duration-300 ease-out starting:translate-y-1 starting:opacity-0"
      >
        <span data-thinking-orb className="thinking-orb" aria-hidden />
        <span className="thinking-shimmer text-sm font-medium" aria-hidden>
          Thinking
        </span>
      </div>
      {slow && (
        <p role="status" className="max-w-prose pl-1 text-xs text-pretty text-muted-foreground transition-opacity duration-300 ease-out starting:opacity-0">
          {onComputer
            ? "This one is taking a while. You can leave this chat, but the computer it runs on has to stay on, with the desktop app open."
            : "This one is taking a while. You can leave: the reply will be here when you're back."}
        </p>
      )}
    </div>
  );
}
