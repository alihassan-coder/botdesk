import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Kbd } from "@/components/ui/kbd";
import type { SlashCommand } from "@/data/types";

/**
 * `/help`: every slash command, with an example of what to write after it. Picking one puts it in
 * the message box, ready for your words; one that needs no words (Approvals, Stop) is done at once.
 */
export function SlashCommandHelp({
  open,
  onOpenChange,
  commands,
  onPick,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  commands: SlashCommand[];
  onPick: (command: SlashCommand) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Slash commands</DialogTitle>
          <DialogDescription>
            Type <Kbd>/</Kbd> at the start of a message to use one. The bot reads it as a clear instruction, and still asks
            before anything risky.
          </DialogDescription>
        </DialogHeader>
        <ul aria-label="Slash commands" className="-mx-3 flex max-h-[60vh] flex-col gap-0.5 overflow-y-auto p-0.5">
          {commands.map((command) => (
            <li key={command.name}>
              <button
                type="button"
                onClick={() => onPick(command)}
                className="block w-full rounded-xl px-3 py-2 text-left outline-none hover:bg-accent focus-visible:bg-accent focus-visible:ring-2 focus-visible:ring-ring/50"
              >
                <span className="block truncate text-sm">
                  <span className="font-medium">/{command.name}</span>
                  {command.argsHint && <span className="text-muted-foreground"> {command.argsHint}</span>}
                </span>
                <span className="mt-0.5 block text-xs text-muted-foreground">{command.description}</span>
              </button>
            </li>
          ))}
        </ul>
      </DialogContent>
    </Dialog>
  );
}
