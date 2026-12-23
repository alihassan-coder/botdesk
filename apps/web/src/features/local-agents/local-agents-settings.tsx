"use client";

import Link from "next/link";
import { useEffect } from "react";
import { Download, Laptop } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { actions, useAuthStatus, useIsDemo, useLocalAgentsBridge, type LocalAgentsBridge } from "@/data/store";
import { SettingsSection } from "@/features/settings/settings-shell";
import { AlwaysOnCard } from "./always-on-card";
import { AppUnreachable } from "./app-unreachable";
import { AppVersionCard } from "./app-version-card";
import { LinkedDesktops } from "./linked-desktops";
import { LocalAgentsTools } from "./local-agents-tools";
import { ThisComputerCard } from "./this-computer-card";

/**
 * Settings → Local agents (ADR 0033): the coding tools on your own computers (Claude Code, Codex…)
 * working for your bots. In a browser it explains them and lists your linked computers; in the
 * desktop app it's about this computer first: link it, its folder, its tools, then the app's version.
 * Both add a computer that's always on (ADR 0052), once there's a command to run there: `commandReady`.
 */
export function LocalAgentsSettings({ commandReady }: { commandReady: boolean }) {
  const bridge = useLocalAgentsBridge();
  const authStatus = useAuthStatus();
  const canAddAlwaysOn = useIsDemo() || commandReady;

  useEffect(() => {
    if (authStatus === "signed-in") void actions.loadDesktops();
  }, [authStatus]);

  // Rendered on the server, it can't tell a browser from the app yet.
  if (!bridge.known) return <Skeleton className="h-48 rounded-2xl" aria-label="Loading local agents" />;
  if (!bridge.inDesktopApp) return <InABrowser canAddAlwaysOn={canAddAlwaysOn} />;

  return (
    <div className="flex flex-col gap-8">
      <SettingsSection title="This computer" description="Coding tools here, like Claude Code and Codex, working for your bots when you ask them.">
        <ThisComputer bridge={bridge} />
      </SettingsSection>
      <SettingsSection title="Your other computers">
        <LinkedDesktops except={bridge.state?.desktopId} empty="No other computers. Open the desktop app on another one to link it." />
        {canAddAlwaysOn && <AlwaysOnCard />}
      </SettingsSection>
      <SettingsSection title="Desktop app">
        <AppVersionCard appVersion={bridge.appVersion} />
      </SettingsSection>
      <Ownership />
    </div>
  );
}

/** The logos are other companies' marks: they're here only to show which tool is which. */
function Ownership() {
  return <p className="text-xs text-pretty text-muted-foreground">Tool names and logos belong to their owners and only show which tools you have.</p>;
}

/** This computer in the desktop app: linking it, its folder and its tools. First-time setup shows it too. */
export function ThisComputer({ bridge }: { bridge: LocalAgentsBridge }) {
  if (!bridge.available) {
    return (
      <div className="flex flex-wrap items-center gap-3 rounded-2xl border p-4">
        <p className="min-w-0 flex-1 basis-56 text-sm text-pretty">
          This version of the desktop app{bridge.appVersion ? ` (${bridge.appVersion})` : ""} can&apos;t run local agents yet.
        </p>
        <Button size="sm" asChild>
          <Link href="/downloads">Update the desktop app</Link>
        </Button>
      </div>
    );
  }
  if (!bridge.state) return bridge.failed ? <AppUnreachable /> : <Skeleton className="h-40 rounded-2xl" aria-label="Asking the desktop app" />;
  return (
    <div className="flex flex-col gap-4">
      <ThisComputerCard state={bridge.state} brokenLink={bridge.state.linked && bridge.brokenLinkId === bridge.state.desktopId} />
      <LocalAgentsTools state={bridge.state} />
    </div>
  );
}

function InABrowser({ canAddAlwaysOn }: { canAddAlwaysOn: boolean }) {
  return (
    <div className="flex flex-col gap-8">
      <SettingsSection title="Local agents" description="Coding tools on your own computer, working for your bots.">
        <div className="flex flex-wrap items-center gap-4 rounded-2xl border p-4">
          <span className="grid size-9 shrink-0 place-items-center rounded-[10px] bg-brand/10 text-brand">
            <Laptop className="size-4.5" aria-hidden />
          </span>
          <p className="min-w-0 flex-1 basis-64 text-sm text-pretty">
            Your bots can use the Claude Code, Codex or OpenCode you already pay for, signed in as you. They run on your computer, in the
            BotDesk desktop app.
          </p>
          <Button asChild>
            <Link href="/downloads">
              <Download aria-hidden /> Get the desktop app
            </Link>
          </Button>
        </div>
      </SettingsSection>
      <SettingsSection title="Your computers">
        <LinkedDesktops empty="No computer is linked yet. Open the desktop app and choose Use this computer." />
        {canAddAlwaysOn && <AlwaysOnCard />}
      </SettingsSection>
      <Ownership />
    </div>
  );
}
