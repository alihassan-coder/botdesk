import Link from "next/link";
import { useEffect } from "react";
import { Download } from "lucide-react";
import { LocalAgentLogo } from "@/components/local-agent-logo";
import { Button } from "@/components/ui/button";
import { actions, useAuthStatus, useDefaultModel, useLocalAgentsBridge } from "@/data/store";
import { ThisComputer } from "@/features/local-agents/local-agents-settings";
import { AgentPick } from "./agent-pick";

const LOOK_AGAIN_MS = 3_000;

/**
 * "Use a plan you already have" (ADR 0033): in a browser, what it is and the desktop app to get; in
 * the app, this computer to link, its tools, and which of them bots use.
 */
export function PlanWay() {
  const { inDesktopApp } = useLocalAgentsBridge();
  return inDesktopApp ? <InTheApp /> : <GetTheApp />;
}

function GetTheApp() {
  return (
    <div className="flex flex-col gap-4 rounded-2xl border p-4 text-sm">
      <div className="flex items-start gap-3">
        <span className="flex shrink-0 gap-1.5 pt-0.5" aria-hidden>
          {["claude-code", "codex", "opencode"].map((agent) => <LocalAgentLogo key={agent} agent={agent} className="size-5" />)}
        </span>
        <p className="text-pretty">
          Your bots work through the AI tool you&apos;re signed in to, on your own computer, with the plan you already pay for. Get the
          desktop app and sign in: setup carries on there and finds your tools.
        </p>
      </div>
      <Button asChild className="self-start">
        {/* A new tab, so this page stays where it is. */}
        <Link href="/downloads" target="_blank"><Download aria-hidden /> Get the desktop app</Link>
      </Button>
      <NoPlan />
    </div>
  );
}

function InTheApp() {
  const bridge = useLocalAgentsBridge();
  const signedIn = useAuthStatus() === "signed-in";
  const ready = bridge.state?.linked ? bridge.state.agents.filter((agent) => agent.status === "ready") : [];
  useKeepLooking(ready.some((agent) => !agent.usesApiKey));

  useEffect(() => {
    if (signedIn) void actions.loadDesktops();
  }, [signedIn]);

  return (
    <div className="flex flex-col gap-4">
      <ThisComputer bridge={bridge} />
      <AgentPick agents={ready} />
      <NoPlan />
    </div>
  );
}

/** The app tells the API about this computer's tools a moment after it's linked: ask until it has. */
function useKeepLooking(hasPlan: boolean) {
  const nothingYet = useDefaultModel() === null;
  const waiting = hasPlan && nothingYet;
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => void actions.loadModels({ refresh: true }), LOOK_AGAIN_MS);
    return () => clearInterval(timer);
  }, [waiting]);
}

function NoPlan() {
  return (
    <p className="text-sm text-pretty text-muted-foreground">
      No plan?{" "}
      <a href="https://opencode.ai" target="_blank" rel="noreferrer" className="font-medium text-foreground underline underline-offset-4">OpenCode</a>
      {" "}is free to install and has some free models for now.
    </p>
  );
}
