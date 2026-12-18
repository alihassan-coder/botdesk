import { useTransition } from "react";
import { RefreshCw, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { actions } from "@/data/store";
import type { LocalAgentsState } from "@/data/types";
import { cn } from "@/lib/utils";
import { LocalAgentRow } from "./local-agent-row";

/**
 * The coding tools the desktop app found on this computer, one row each, with "Check again" for
 * after you install one or sign in. Then the plain warning about what they can do here.
 */
export function LocalAgentsTools({ state }: { state: LocalAgentsState }) {
  const [checking, startChecking] = useTransition();
  const busy = checking || state.detecting;

  const check = () =>
    startChecking(async () => {
      const result = await actions.checkLocalAgents();
      if (!result.ok) toast.error(result.error);
    });

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-3 rounded-2xl border p-4">
        <div className="flex items-center justify-between gap-3">
          <h3 className="font-medium">Tools on this computer</h3>
          <Button size="sm" variant="outline" disabled={busy} onClick={check}>
            <RefreshCw className={cn(busy && "animate-spin motion-reduce:animate-none")} aria-hidden />
            {busy ? "Checking…" : "Check again"}
          </Button>
        </div>
        {state.agents.length === 0 ? (
          <p className="text-sm text-muted-foreground">{busy ? "Looking for Claude Code, Codex and others…" : "No tools found yet."}</p>
        ) : (
          <ul className="flex flex-col divide-y" aria-label="Tools on this computer" aria-busy={busy || undefined}>
            {state.agents.map((agent) => (
              <LocalAgentRow key={agent.id} agent={agent} />
            ))}
          </ul>
        )}
      </div>
      <p className="flex items-start gap-2 text-sm text-pretty text-muted-foreground">
        <ShieldCheck className="mt-0.5 size-4 shrink-0" aria-hidden />
        Tools work in this folder with your permissions. BotDesk asks you before they edit files or run commands, as your bot&apos;s
        security level says.
      </p>
    </div>
  );
}
