import type { Metadata, Viewport } from "next";
import { LandingPage } from "@/features/site/landing-page";

const description =
  "Give a job to your own team of AI bots. They divide the work, use your apps, and ask you before anything risky. Free and open source.";

export const metadata: Metadata = {
  title: { absolute: "botdesk: your mind, multiplied" },
  description,
  openGraph: { title: "botdesk: your mind, multiplied", description, type: "website", siteName: "botdesk" },
  twitter: { card: "summary_large_image", title: "botdesk: your mind, multiplied", description },
};

/* The browser's own bar takes the colour of the field the page opens on. */
export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#3b30ff" },
    { media: "(prefers-color-scheme: dark)", color: "#1a1673" },
  ],
};

export default function Page() {
  return <LandingPage />;
}
