import type { CSSProperties } from "react";
import { BotCharacter, type Mood } from "@botdesk/characters";
import { BotdeskLockup } from "@/features/shell/logo";
import { cn } from "@/lib/utils";
import { TEAM, type SiteBot } from "./team";

/*
 * The footer's logo, as big as the page is wide, with the team living in it: one bot sits in the
 * hole of the d, and two peek over the e and the s. The bots stand behind
 * the letters, so the letters hide whatever isn't in a hole or above a letter.
 *
 * Positions are in the wordmark's own units (features/shell/logo-data.ts): the letters run from
 * x 5.1 to 350.7, the tall letters reach y 27.1, the short ones y ~50, and the baseline is ~101.
 * The box starts 13 units higher than the letters, to leave room for the bots peeking over.
 */
const BOX = { x: 5.1, y: 14, w: 345.6, h: 87.4 };

interface Resident {
  bot: SiteBot;
  mood: Mood;
  /** The character's square box: top-left corner and width, in wordmark units. */
  x: number;
  y: number;
  size: number;
  /** Peeking bots show their light; the ones in the holes would only have it cut off. */
  light: boolean;
}

/*
 * The d's hole runs 166.1–185.2 across, 65.5–85.6 down. A 24-unit box puts a body about 15 units
 * wide in the middle of it (these shapes' faces sit near 55%). The b and the o stay plain: the
 * owner found bots in all three holes too busy next to the o's light.
 * The peekers' faces sit about 41 units down, so their eyes clear the e and the s (tops at ~50).
 */
const RESIDENTS: Resident[] = [
  { bot: TEAM.sales, mood: "ready", x: 163.65, y: 61.9, size: 24, light: false },
  { bot: TEAM.inbox, mood: "ready", x: 209.5, y: 18.6, size: 40, light: true },
  { bot: TEAM.researcher, mood: "thinking", x: 255.2, y: 15.1, size: 40, light: true },
];

const pct = (value: number, of: number) => `${(value / of) * 100}%`;

export function LivingWordmark({ className }: { className?: string }) {
  return (
    <div className={cn("relative w-full", className)} style={{ aspectRatio: `${BOX.w} / ${BOX.h}` }}>
      {RESIDENTS.map(({ bot, mood, x, y, size, light }) => (
        <BotCharacter
          key={bot.name}
          shape={bot.shape}
          color={bot.color}
          mood={mood}
          light={light}
          track
          reacts
          className="absolute block h-auto overflow-visible"
          style={
            {
              left: pct(x - BOX.x, BOX.w),
              top: pct(y - BOX.y, BOX.h),
              width: pct(size, BOX.w),
            } satisfies CSSProperties
          }
        />
      ))}
      {/* The letters in front, along the bottom (the box's extra room is above them). The pointer
          passes through them to the bots behind. */}
      <BotdeskLockup className="pointer-events-none absolute bottom-0 left-0 h-auto w-full text-(--site-ink)" />
    </div>
  );
}
