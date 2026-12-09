import type { Metadata, Viewport } from "next";
import { DownloadsPage } from "@/features/site/downloads-page";
import { getLatestDesktopRelease } from "@/features/site/latest-release";

const description = "Get the BotDesk desktop app for Windows, macOS and Linux: your team in its own window, with a notification when a bot needs your approval.";

export const metadata: Metadata = {
  title: "Download the desktop app",
  description,
  openGraph: { title: "Download BotDesk for your desktop", description, type: "website", siteName: "botdesk" },
};

/* The page opens on the field, like the landing page. */
export const viewport: Viewport = { themeColor: "#3b30ff" };

/** `/downloads`: the desktop app, from the newest GitHub release (cached: see latest-release.ts). */
export default async function Page() {
  return <DownloadsPage release={await getLatestDesktopRelease()} />;
}
