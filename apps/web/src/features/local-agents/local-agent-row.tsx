import { TriangleAlert } from "lucide-react";
import { LocalAgentLogo } from "@/components/local-agent-logo";
import { CodeBlockCopyButton } from "@/components/ui/code-block";
import type { LocalAgent, LocalAgentStatus } from "@/data/types";
import { INSTALL_PAGES } from "@/lib/local-agents";
import { cn } from "@/lib/utils";

/** A dot and a word for each status: green works, amber needs you, grey isn't there, red went wrong. */
const STATUS: Record<LocalAgentStatus, { label: string; dot: string }> = {
  ready: { label: "Ready", dot: "bg-success" },
  signed_out: { label: "Signed out", dot: "bg-working" },
  not_installed: { label: "Not installed", dot: "bg-muted-foreground/40" },
  error: { label: "Couldn't check", dot: "bg-destructive" },
};

const modelCount = (n: number) => (n === 1 ? "1 model" : `${n} models`);

/**
 * One coding tool on this computer (Settings → Local agents): what it is, whether bots can use it,
 * and what to do when they can't. Signed out shows the command that signs in, to copy into a terminal.
 */
export function LocalAgentRow({ agent }: { agent: LocalAgent }) {
  const status = STATUS[agent.status];
  const absent = agent.status === "not_installed";
  return (
    <li className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
      {/* A neutral tile, so one-colour logos (they follow the text) show in light and dark. */}
      <span className={cn("grid size-9 shrink-0 place-items-center rounded-[10px] bg-muted text-foreground", absent && "opacity-50 grayscale")}>
        <LocalAgentLogo agent={agent.id} className="size-5" />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        {/* The status sits at the end of the name's line, so the details below get the full width. */}
        <div className="flex flex-wrap items-baseline gap-x-2">
          <span className={cn("font-medium", absent && "text-muted-foreground")}>{agent.name}</span>
          {agent.version && <span className="text-xs text-muted-foreground tabular-nums">{agent.version}</span>}
          <span className="ml-auto flex items-center gap-1.5 self-center text-sm">
            <span className={cn("size-2 rounded-full", status.dot)} aria-hidden />
            <span className={cn(agent.status === "ready" ? "text-foreground" : "text-muted-foreground")}>{status.label}</span>
          </span>
        </div>
        <Details agent={agent} />
      </div>
    </li>
  );
}

function Details({ agent }: { agent: LocalAgent }) {
  switch (agent.status) {
    case "ready":
      return (
        <>
          <p className="text-sm text-muted-foreground">
            {[agent.detail, agent.models.length > 0 ? modelCount(agent.models.length) : null].filter(Boolean).join(" · ")}
          </p>
          {agent.usesApiKey && (
            <p className="flex items-start gap-1.5 text-sm text-pretty">
              <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-working" aria-hidden />
              Uses an API key, so that key is billed, not your plan.
            </p>
          )}
        </>
      );
    case "signed_out":
      return agent.signInCommand ? (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground">
          To sign in, run
          <span className="inline-flex items-center gap-0.5 rounded-md border bg-muted/50 py-0.5 pr-0.5 pl-2 whitespace-nowrap">
            <code translate="no" className="font-mono text-xs text-foreground">{agent.signInCommand}</code>
            <CodeBlockCopyButton value={agent.signInCommand} aria-label={`Copy ${agent.signInCommand}`} className="size-6" />
          </span>
          in a terminal, then check again.
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">Sign in to it in a terminal, then check again.</p>
      );
    case "error":
      return <p className="text-sm text-pretty text-muted-foreground">{agent.detail ?? "It didn't answer. Check again in a moment."}</p>;
    case "not_installed":
      return (
        <p className="text-sm text-muted-foreground">
          <a href={INSTALL_PAGES[agent.id]} target="_blank" rel="noreferrer" className="text-foreground underline underline-offset-4">
            How to install {agent.name}
          </a>
          , then check again.
        </p>
      );
  }
}
