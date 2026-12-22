import { useId, useState } from "react";
import Link from "next/link";
import { ChevronDown } from "lucide-react";
import { toast } from "sonner";
import { LocalAgentLogo } from "@/components/local-agent-logo";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { actions, useBot, useBots, useDesktops, useModelProviders, useModels, type ActiveRun } from "@/data/store";
import { takeoverChoices, type Takeover } from "@/lib/takeover";

/**
 * Hand work that waits to a model that can do it now (ADR 0040): another agent on your computers, or a
 * connected provider's model. A menu rather than a picker: one press opens it, the next one hands it over.
 */
export function UseAnotherModel({ run, hasWork }: { run: ActiveRun; hasWork: boolean }) {
  const turn = run.localTurn!;
  const bot = useBot(run.botId);
  const team = useBots();
  const desktops = useDesktops();
  const models = useModels();
  const providers = useModelProviders();
  const [isSwitching, setIsSwitching] = useState(false);
  const whatHappensId = useId();
  const choices = takeoverChoices({ turn, bot, team, desktops: desktops.items, models, providers });
  const hasChoices = choices.agents.length + choices.models.length > 0;

  async function hand(to: Takeover) {
    setIsSwitching(true);
    const result = await actions.switchLocalTurn(run.id, to.modelId);
    if (result.ok) return; // the line goes when the work moves on
    setIsSwitching(false);
    toast.error(result.error);
  }

  return (
    // Asked as it opens: which of your computers are on, and what's ready there, changes by the minute.
    <DropdownMenu onOpenChange={(open) => open && void actions.loadDesktops()}>
      <DropdownMenuTrigger asChild>
        <Button size="sm" variant="outline" className="pointer-coarse:h-11 pointer-coarse:px-4" disabled={isSwitching}>
          {isSwitching && <Spinner />} Use another model <ChevronDown data-icon="inline-end" className="opacity-60" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" aria-describedby={whatHappensId} className="w-72 max-w-[calc(100vw-2rem)]">
        <p id={whatHappensId} className="px-1.5 py-1 text-xs text-pretty text-muted-foreground">{whatHappens(bot?.name ?? "The bot", hasWork)}</p>
        <DropdownMenuSeparator />
        {choices.agents.length > 0 && <Choices label="On your computer" choices={choices.agents} onPick={hand} />}
        {choices.models.length > 0 && <Choices label={`Without the files on ${turn.desktopName}`} choices={choices.models} onPick={hand} />}
        {!hasChoices &&
          (desktops.status === "loading" ? (
            <p className="px-1.5 py-1 text-sm text-muted-foreground">Looking for what&apos;s ready…</p>
          ) : (
            <DropdownMenuItem asChild className="pointer-coarse:min-h-11">
              <Link href="/settings/models">Nothing else is connected. Add an AI provider</Link>
            </DropdownMenuItem>
          ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

const whatHappens = (name: string, hasWork: boolean) =>
  hasWork
    ? `Just for this task. It's told what ${name} already did, and goes on from there.`
    : "Just for this task. Nothing was started yet, so it starts with your request.";

function Choices({ label, choices, onPick }: { label: string; choices: Takeover[]; onPick: (choice: Takeover) => void }) {
  return (
    <DropdownMenuGroup>
      <DropdownMenuLabel>{label}</DropdownMenuLabel>
      {choices.map((choice) => (
        <DropdownMenuItem key={choice.modelId} className="pointer-coarse:min-h-11" onSelect={() => onPick(choice)}>
          {choice.agent && <LocalAgentLogo agent={choice.agent} />}
          <span className="min-w-0 truncate">{choice.name}</span>
          <span className="ml-auto shrink-0 pl-2 text-xs text-muted-foreground">{choice.from}</span>
        </DropdownMenuItem>
      ))}
    </DropdownMenuGroup>
  );
}
