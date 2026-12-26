"use client";

import Link from "next/link";
import { Button } from "@/components/ui/button";
import { actions, useCurrentUser, useMySlack } from "@/data/store";
import { SettingsSection } from "./settings-shell";
import { ConnectSlack } from "./connect-slack";
import { SlackConnected } from "./slack-connected";
import { useLoaded } from "./use-loaded";

/** Settings → You → Slack (ADR 0063): connect your own Slack account, and what your bots may do there. */
export function SlackSettings() {
  const mine = useMySlack();
  const problem = useLoaded(actions.loadMySlack);

  return (
    <SettingsSection title="Slack" description="Write to your bots from Slack. They answer there, send finished files, and ask before they act.">
      {problem && !mine ? (
        <p role="alert" className="text-sm text-destructive">{problem}</p>
      ) : !mine ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : mine.unavailable && !mine.account ? (
        <p className="text-sm text-muted-foreground">{mine.unavailable}</p>
      ) : mine.workspace === null ? (
        <NotSetUp />
      ) : (
        <div className="flex max-w-xl flex-col gap-6">
          {!mine.working && (
            <p role="alert" className="text-sm text-destructive">
              {mine.unavailable ?? <>Slack isn&apos;t working right now. An owner or admin sees why under <Link href="/settings/team/slack" className="underline underline-offset-4">Your team</Link>.</>}
            </p>
          )}
          {mine.account ? <SlackConnected mine={mine} account={mine.account} /> : <ConnectSlack workspace={mine.workspace} openUrl={mine.openUrl} />}
        </div>
      )}
    </SettingsSection>
  );
}

function NotSetUp() {
  const canManage = useCurrentUser().role !== "member";
  if (!canManage) return <p className="text-sm text-muted-foreground">Ask an owner to set up Slack first.</p>;
  return (
    <div className="flex flex-col items-start gap-3 text-sm">
      <p className="text-muted-foreground">Slack isn&apos;t set up for this organization yet. It takes a few minutes, once.</p>
      <Button asChild className="max-sm:h-11"><Link href="/settings/team/slack">Set up Slack</Link></Button>
    </div>
  );
}
