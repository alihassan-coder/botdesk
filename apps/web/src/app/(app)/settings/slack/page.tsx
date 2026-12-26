import type { Metadata } from "next";
import { SlackSettings } from "@/features/settings/slack-settings";

export const metadata: Metadata = { title: "Slack · Settings" };

export default function SlackSettingsPage() {
  return <SlackSettings />;
}
