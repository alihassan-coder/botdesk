import type { Metadata, Viewport } from "next";
import { LandingPage } from "@/features/site/landing-page";
import { getLatestDesktopRelease } from "@/features/site/latest-release";
import { SignedInRedirect } from "@/features/site/signed-in-redirect";

const description =
  "Give a job to your own team of AI bots. They divide the work, use your apps, and ask you before anything risky. Free and open source.";

export const metadata: Metadata = {
  title: { absolute: "botdesk: your mind, multiplied" },
  description,
  openGraph: { title: "botdesk: your mind, multiplied", description, type: "website", siteName: "botdesk" },
  twitter: { card: "summary_large_image", title: "botdesk: your mind, multiplied", description },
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
