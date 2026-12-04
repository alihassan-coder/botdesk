import { useMemo, useState } from "react";
import type { SlashCommand } from "@/data/types";
import { activeSlashCommand, rankSlashCommands, type ActiveSlashCommand } from "@/lib/slash-commands";

/**
 * The `/` list's state for the message box: open while the message starts with `/` and letters
 * that match a command, with one highlighted. `update` follows the text and caret as you type.
 */
export function useSlashCommandMenu(commands: SlashCommand[]) {
  const [active, setActive] = useState<ActiveSlashCommand | null>(null);
  const [index, setIndex] = useState(0);
  const matches = useMemo(() => (active ? rankSlashCommands(active.query, commands) : []), [active, commands]);
  const open = matches.length > 0;
  const highlighted = open ? matches[Math.min(index, matches.length - 1)] : undefined;

  return {
    open,
    matches,
    highlighted,
    activeIndex: highlighted ? matches.indexOf(highlighted) : -1,
    setIndex,
    update(text: string, caret: number) {
      const next = activeSlashCommand(text, caret);
      if (next?.query !== active?.query) setIndex(0);
      setActive(next);
    },
    move(step: 1 | -1) {
      if (highlighted) setIndex((matches.indexOf(highlighted) + step + matches.length) % matches.length);
    },
    close: () => setActive(null),
  };
}
