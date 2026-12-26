"use client";

import { useState } from "react";
import { actions, useCurrentUser, useSlackTeam } from "@/data/store";
import { SettingsSection } from "./settings-shell";
import { SlackAppCard } from "./slack-app-card";
import { SlackSetup } from "./slack-setup";
import { useLoaded } from "./use-loaded";

/**
 * Settings → Your team → Slack app (ADR 0063): the organization makes one small Slack app of its own, once, and
 * pastes its two keys. Then every member connects their own Slack under You.
 */
export function SlackTeamSettings() {
  const slack = useSlackTeam();
  const canManage = useCurrentUser().role !== "member";
  const problem = useLoaded(actions.loadSlackTeam);
  const [changing, setChanging] = useState(false);

  return (
    <SettingsSection title="Slack app" description="Let your team write to their bots from Slack. You make a small Slack app for your organization. It takes a few minutes, once.">
      {problem && !slack ? (
        <p role="alert" className="text-sm text-destructive">{problem}</p>
      ) : !slack ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : slack.unavailable && !slack.app ? (
        <p className="text-sm text-muted-foreground">{slack.unavailable}</p>
      ) : slack.app && !changing ? (
        <SlackAppCard app={slack.app} canManage={canManage} onChangeKeys={() => setChanging(true)} />
      ) : canManage ? (
        <SlackSetup makeAppUrl={slack.app ? undefined : slack.makeAppUrl} onDone={() => setChanging(false)} onCancel={slack.app ? () => setChanging(false) : undefined} />
      ) : (
        <p className="text-sm text-muted-foreground">Slack isn&apos;t set up yet. An owner or admin can do it here.</p>
      )}
    </SettingsSection>
  );
}
