import { useBot } from "@/data/store";

/**
 * Shown while a bot is thinking and hasn't written any words yet: the online light from BotDesk's
 * logo, as one ultramarine orb breathing with a soft halo, and "Thinking" with a light sweeping
 * through it. It fades in as it appears; with reduced motion the orb holds still and the word
 * stays plain (globals.css: `.thinking-orb`, `.thinking-shimmer`).
 */
export function ThinkingIndicator({ botId }: { botId: string }) {
  const bot = useBot(botId);

  return (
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
  );
}
