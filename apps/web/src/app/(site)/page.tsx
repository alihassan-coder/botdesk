import type { Metadata, Viewport } from "next";
import { LandingPage } from "@/features/site/landing-page";
import { getLatestDesktopRelease } from "@/features/site/latest-release";
import { SignedInRedirect } from "@/features/site/signed-in-redirect";

const title = "BotDesk: a team of AI bots that shows its work";
const description =
  "Give a job to your own team of AI bots. They split it up, ask before anything risky and put a receipt under the result. Free, and it runs on the AI you already pay for.";

export const metadata: Metadata = {
  title: { absolute: title },
  description,
  openGraph: { title, description, type: "website", siteName: "botdesk" },
  twitter: { card: "summary_large_image", title, description },
};

/* The browser's own bar takes the colour of the field the page opens on: the same bright blue in light and dark. */
export const viewport: Viewport = { themeColor: "#3b30ff" };

/**
 * `/`: the landing page. Someone signed in on this device (not a guest) goes on to the app at /home.
 * The desktop download comes from the newest GitHub release (cached: see latest-release.ts).
 */
export default async function Page() {
  const release = await getLatestDesktopRelease();
  return (
    <>
      <SignedInRedirect />
      <LandingPage release={release} />
    </>
  );
}
