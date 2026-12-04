import { useEffect, useRef } from "react";
import type { SlashCommand } from "@/data/types";
import { Kbd } from "@/components/ui/kbd";
import { cn } from "@/lib/utils";

export const SLASH_COMMAND_LIST_ID = "slash-command-suggestions";
export const slashCommandOptionId = (command: SlashCommand) => `slash-command-${command.name}`;

/**
 * The list that opens above the message box when a message starts with `/`, the twin of the @ list.
 * Focus stays in the box: arrows move the highlight, Enter or Tab picks, Escape closes.
 */
export function SlashCommandSuggestions({
  commands,
  activeIndex,
  onPick,
  onHover,
}: {
  commands: SlashCommand[];
  activeIndex: number;
  onPick: (command: SlashCommand) => void;
  onHover: (index: number) => void;
}) {
  const listRef = useRef<HTMLUListElement>(null);
  // Arrow keys can move past the rows in view; keep the highlighted one visible.
  useEffect(() => {
    listRef.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  return (
    <div className="absolute inset-x-0 bottom-full z-20 mb-2 overflow-hidden rounded-2xl border bg-popover text-popover-foreground shadow-lg">
      <p className="px-3 pt-2.5 pb-1 text-xs font-medium text-muted-foreground">Slash commands</p>
      <ul ref={listRef} id={SLASH_COMMAND_LIST_ID} role="listbox" aria-label="Slash commands" className="max-h-72 overflow-y-auto p-1.5">
        {commands.map((command, index) => (
          <li
            key={command.name}
            id={slashCommandOptionId(command)}
            role="option"
            aria-selected={index === activeIndex}
            // Keep focus (and the caret) in the message box.
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => onPick(command)}
            onMouseMove={() => onHover(index)}
            className={cn(
              "flex min-h-11 cursor-pointer items-start gap-3 rounded-xl px-2.5 py-2",
              index === activeIndex && "bg-accent text-accent-foreground",
            )}
          >
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm">
                <span className="font-medium">/{command.name}</span>
                {command.argsHint && <span className="text-muted-foreground"> {command.argsHint}</span>}
              </span>
              <span className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{command.description}</span>
            </span>
            {index === activeIndex && (
              // Pointer users see the row; keyboard users see that Enter picks it. Screen readers hear the option.
              <Kbd aria-hidden className="mt-0.5 shrink-0 bg-background/70">↵</Kbd>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
