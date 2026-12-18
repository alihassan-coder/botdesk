import type { Metadata } from "next";
import { LocalAgentsSettings } from "@/features/local-agents/local-agents-settings";

export const metadata: Metadata = { title: "Local agents · Settings" };

export default function LocalAgentsSettingsPage() {
  return <LocalAgentsSettings />;
}
