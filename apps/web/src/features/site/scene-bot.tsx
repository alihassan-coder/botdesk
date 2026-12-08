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
  /** Another bot is about to take this place (the visitor picked a new job): fade out. */
  leaving?: boolean;
  /** Fade in when a new bot takes the place. Off until a job is picked, so the first paint is still. */
  enter?: boolean;
  className?: string;
  /** The character's box; the lines meet it. */
  characterClassName?: string;
  children?: React.ReactNode;
}

/*
 * Swapping bots: the one leaving fades out with a little blur in 150ms (an exit), the next one
 * fades in from the same in 250ms. A whole new character is drawn, so each bot keeps its own
 * shape and colour. With reduced motion the swap is instant, like the rest of the scene.
 */
const FADE =
  "motion-safe:transition-[opacity,filter,scale] motion-safe:duration-250 motion-safe:ease-[cubic-bezier(0.23,1,0.32,1)] data-leaving:opacity-0 motion-safe:data-leaving:blur-[4px] motion-safe:data-leaving:duration-150";
const FADE_IN = "motion-safe:starting:opacity-0 motion-safe:starting:blur-[4px]";
const SHRINK = "motion-safe:data-leaving:scale-[0.96]";
const GROW = "motion-safe:starting:scale-[0.96]";

/**
 * One bot in the hand-off scene: its character, its name, and what it's doing now.
 * The character is decorative; the name and the line say everything in text.
 */
export function SceneBot({ id, bot, state, track, handle, leaving, enter, className, characterClassName, children }: SceneBotProps) {
  const fade = cn(FADE, enter && FADE_IN);
  return (
    <div data-row={id} className={cn("flex items-center gap-3", className)}>
      <span data-anchor={id} className={cn("block shrink-0", characterClassName)}>
        {/* Keyed by the bot, so a new one is a new character rather than a recoloured one. */}
        <span key={bot.name} data-leaving={leaving || undefined} className={cn("block", fade, SHRINK, enter && GROW)}>
          <BotCharacter ref={handle} shape={bot.shape} color={bot.color} mood={state.mood} track={track} reacts className="block h-auto w-full overflow-visible" />
        </span>
      </span>
      <div key={bot.name} data-leaving={leaving || undefined} className={cn("min-w-0", fade)}>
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
