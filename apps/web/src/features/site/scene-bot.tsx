import type { Ref } from "react";
import { BotCharacter, type CharacterHandle } from "@botdesk/characters";
import { cn } from "@/lib/utils";
import type { BotState } from "./handoff-story";
import type { SiteBot } from "./team";

interface SceneBotProps {
  id: string;
  bot: SiteBot;
  state: BotState;
  track: boolean;
  handle: Ref<CharacterHandle>;
  className?: string;
  /** The character's box; the lines meet it. */
  characterClassName?: string;
  children?: React.ReactNode;
}

/**
 * One bot in the hand-off scene: its character, its name, and what it's doing now.
 * The character is decorative; the name and the line say everything in text.
 */
export function SceneBot({ id, bot, state, track, handle, className, characterClassName, children }: SceneBotProps) {
  return (
    <div data-row={id} className={cn("flex items-center gap-3", className)}>
      <span data-anchor={id} className={cn("block shrink-0", characterClassName)}>
        <BotCharacter ref={handle} shape={bot.shape} color={bot.color} mood={state.mood} track={track} reacts className="block h-auto w-full overflow-visible" />
      </span>
      <div className="min-w-0">
        <p className="text-[17px] leading-tight font-semibold">{bot.name}</p>
        {/* Keyed by the line, so each change cross-fades in. */}
        <p key={state.line} className="scene-swap mt-0.5 text-[15px] leading-snug text-(--site-muted)">
          {state.line}
        </p>
        {children}
      </div>
    </div>
  );
}
