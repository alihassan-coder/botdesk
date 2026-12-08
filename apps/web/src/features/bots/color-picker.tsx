import { Check } from "lucide-react";
import { cn } from "@/lib/utils";
import type { BotAvatarColor } from "@/data/types";
import { BOT_COLOR_HEX } from "./bot-avatar";

const COLORS = Object.keys(BOT_COLOR_HEX) as BotAvatarColor[];
/** Deep colours take a white check mark; the bright ones a dark one, so it stays visible. */
const WHITE_CHECK = new Set<BotAvatarColor>(["indigo", "slate"]);

/** A row of colour swatches for a bot's avatar. Works with the keyboard like a radio group. */
export function ColorPicker({ value, onChange }: { value: BotAvatarColor; onChange: (color: BotAvatarColor) => void }) {
  return (
    <div role="radiogroup" aria-label="Colour" className="flex flex-wrap gap-2">
      {COLORS.map((color) => {
        const selected = color === value;
        return (
          <button
            key={color}
            type="button"
            role="radio"
            aria-checked={selected}
            aria-label={color}
            onClick={() => onChange(color)}
            style={{ backgroundColor: BOT_COLOR_HEX[color], color: WHITE_CHECK.has(color) ? "#fff" : "#0E0E14" }}
            className={cn(
              "grid size-8 place-items-center rounded-full outline-none transition-transform hover:scale-105 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
              selected && "ring-2 ring-foreground ring-offset-2 ring-offset-background",
            )}
          >
            {selected && <Check className="size-4" />}
          </button>
        );
      })}
    </div>
  );
}
