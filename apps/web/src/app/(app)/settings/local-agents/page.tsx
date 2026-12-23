import type { Metadata } from "next";
import { LocalAgentsSettings } from "@/features/local-agents/local-agents-settings";
import { getLatestDesktopRelease } from "@/features/site/latest-release";
import { commandArchive } from "@/lib/desktop-release";

export const metadata: Metadata = { title: "Local agents · Settings" };

/** The `botdesk` command comes with the desktop releases (cached: see latest-release.ts); one from before it has none. */
export default async function LocalAgentsSettingsPage() {
  return <LocalAgentsSettings commandReady={commandArchive(await getLatestDesktopRelease()) !== null} />;
}
