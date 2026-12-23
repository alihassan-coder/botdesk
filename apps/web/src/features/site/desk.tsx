import type { ReactNode, Ref } from "react";
import { BotCharacter, type CharacterHandle, type Mood } from "@botdesk/characters";
import { cn } from "@/lib/utils";
import type { SiteBot } from "./team";

export interface DeskBot {
  /** Tells the bots apart when a name can change. Its name by default. */
  id?: string;
  bot: SiteBot;
  mood: Mood;
  handle?: Ref<CharacterHandle>;
  /** Its size, as `[--desk-bot:8rem]`, when it isn't the row's. */
  className?: string;
}

interface DeskProps {
  bots: DeskBot[];
  /** Stands next to the bots, above the desk (the hero's words). */
  beside?: ReactNode;
  children: ReactNode;
  className?: string;
  botsClassName?: string;
  panelClassName?: string;
}

/**
 * The page's one picture, used everywhere: bots standing behind a desk, and on the desk the work
 * they're doing, drawn as the app draws it. The desk's edge hides their feet, their name plates sit
 * on it, and each face follows what happens on the desk. (`.desk` in site.css.)
 */
export function Desk({ bots, beside, children, className, botsClassName, panelClassName }: DeskProps) {
  return (
    <div className={cn("desk", className)}>
      <div className="desk-top">
        {beside}
        <ul className={cn("desk-bots", botsClassName)}>
          {bots.map(({ id, bot, mood, handle, className: size }) => (
            <li key={id ?? bot.name} className={cn("desk-bot", size)}>
              <BotCharacter ref={handle} shape={bot.shape} color={bot.color} mood={mood} track reacts className="block h-auto w-full overflow-visible" />
              <span className="desk-plate">{bot.name}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className={cn("desk-panel site-panel app-window", panelClassName)}>{children}</div>
    </div>
  );
}
