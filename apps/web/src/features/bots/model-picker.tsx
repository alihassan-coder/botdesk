import { useId, useState } from "react";
import Link from "next/link";
import { ChevronsUpDown, Laptop } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { actions, useModelProblems, useModelProviders, useModels, useModelsLoading } from "@/data/store";
import { LocalAgentLogo } from "@/components/local-agent-logo";
import { isLocalModel, localModelLabel, parseLocalModel } from "@/lib/local-agents";
import { formatContextWindow, groupModels } from "@/lib/models";
import { cn } from "@/lib/utils";
import { useOrgDefaultLabel } from "./org-default";

/**
 * Pick a bot's model from the live lists of the org's connected providers: searchable, grouped by
 * provider. "" means the organization's default model, shown with what that is today. With nothing connected, it points to
 * Settings → Models & keys instead. A model that's gone from the lists still shows by its id.
 * `emptyLabel` names the "" choice when it means something else (a backup model: "No backup").
 *
 * Local agents (ADR 0033) come last, as "On your computer": a tool on the computer of whoever asks.
 * Choosing one adds a note that the backup covers everyone else; with no computer linked, one quiet
 * link sets it up. A backup can't be one (`allowLocalAgents={false}`): it's what runs when no computer can.
 */
export function ModelPicker({
  id,
  value,
  onChange,
  emptyLabel: namedEmpty,
  describedBy,
  allowLocalAgents = true,
}: {
  id: string;
  value: string;
  onChange: (modelId: string) => void;
  emptyLabel?: string;
  /** The id of the text that explains this choice (`aria-describedby`). */
  describedBy?: string;
  allowLocalAgents?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const noteId = useId();
  const orgDefault = useOrgDefaultLabel();
  const emptyLabel = namedEmpty ?? orgDefault;
  const allModels = useModels();
  const providers = useModelProviders();
  const models = allowLocalAgents ? allModels : allModels.filter((m) => !isLocalModel(m.id));
  const groups = groupModels(models, providers);
  const selected = models.find((m) => m.id === value);
  const hasLocalModels = models.some((m) => isLocalModel(m.id));
  const showsLocalNote = allowLocalAgents && isLocalModel(value);
  const loading = useModelsLoading();
  const didntLoad = useModelProblems().length > 0;

  // Not known yet, or not read: that isn't the same as having no model.
  if (models.length === 0 && (loading || didntLoad)) {
    return (
      <div id={id} role="status" className="flex flex-wrap items-center gap-2 rounded-xl border border-dashed px-3 py-2 text-sm text-muted-foreground">
        {loading ? "Loading the models…" : "The models didn't load."}
        {!loading && <Button type="button" size="sm" variant="outline" aria-label="Try again to load the models" onClick={() => void actions.loadModels({ refresh: true })}>Try again</Button>}
      </div>
    );
  }

  if (models.length === 0 && !providers.some((p) => p.connected)) {
    return (
      <div id={id} className="flex flex-col gap-1.5 rounded-xl border border-dashed px-3 py-2 text-sm text-muted-foreground">
        <p>
          There&apos;s no AI model to use yet, so this bot can&apos;t answer.{" "}
          <Link href="/settings/models" className="font-medium text-foreground underline underline-offset-4">Add a key in Models &amp; keys</Link>
        </p>
        {allowLocalAgents && <SetUpLocalAgents />}
      </div>
    );
  }

  const pick = (modelId: string) => {
    onChange(modelId);
    setOpen(false);
  };

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            id={id}
            type="button"
            variant="outline"
            role="combobox"
            aria-expanded={open}
            aria-describedby={[describedBy, showsLocalNote ? noteId : undefined].filter(Boolean).join(" ") || undefined}
            className="w-full justify-between font-normal"
          >
            <span className="truncate">{selected?.name ?? (isLocalModel(value) ? localModelLabel(value) : value || emptyLabel)}</span>
            <ChevronsUpDown className="opacity-50" />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-(--radix-popover-trigger-width) min-w-72 p-0" align="start">
          <Command>
            <CommandInput placeholder="Search models" />
            <CommandList>
              <CommandEmpty>No models match that.</CommandEmpty>
              <CommandGroup>
                <CommandItem value={emptyLabel} data-checked={value === ""} onSelect={() => pick("")}>{emptyLabel}</CommandItem>
              </CommandGroup>
              {groups.map((group) => (
                <CommandGroup key={group.providerId} heading={group.providerName}>
                  {group.models.map((m) => (
                    <CommandItem key={m.id} value={`${m.name} ${m.id} ${group.providerName}`} data-checked={m.id === value} onSelect={() => pick(m.id)}>
                      {/* One flexible box, so the context window sits at the right edge, next to the tick. */}
                      <span className="flex min-w-0 flex-1 items-baseline justify-between gap-2">
                        <span className="flex min-w-0 items-center gap-2">
                          {isLocalModel(m.id) && <LocalAgentLogo agent={parseLocalModel(m.id)?.agent ?? ""} />}
                          <span className="truncate">{m.name}</span>
                        </span>
                        <span className="shrink-0 text-xs text-muted-foreground">{formatContextWindow(m)}</span>
                      </span>
                    </CommandItem>
                  ))}
                </CommandGroup>
              ))}
            </CommandList>
            {allowLocalAgents && !hasLocalModels && (
              <div className="border-t p-1">
                <SetUpLocalAgents className="rounded-md px-2 py-1.5 hover:bg-muted focus-visible:bg-muted" />
              </div>
            )}
          </Command>
        </PopoverContent>
      </Popover>
      {showsLocalNote && (
        <p id={noteId} className="flex items-start gap-1.5 text-xs text-pretty text-muted-foreground">
          <Laptop className="mt-px size-3.5 shrink-0" aria-hidden />
          Runs on the computer of whoever asks. Set a backup model for everyone else.
        </p>
      )}
    </>
  );
}

/** The quiet way in for people who already pay for an AI plan: Settings → Local agents. */
function SetUpLocalAgents({ className }: { className?: string }) {
  return (
    <Link
      href="/settings/local-agents"
      className={cn(
        "flex items-center gap-2 text-xs text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50",
        className,
      )}
    >
      <Laptop className="size-3.5 shrink-0" aria-hidden />
      Use your own Claude Code, Codex… on your computer
    </Link>
  );
}
