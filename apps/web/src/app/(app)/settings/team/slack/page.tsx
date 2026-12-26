import type { Metadata } from "next";
import { SlackTeamSettings } from "@/features/settings/slack-team-settings";

export const metadata: Metadata = { title: "Slack app · Settings" };

export default function SlackTeamSettingsPage() {
  return <SlackTeamSettings />;
}
