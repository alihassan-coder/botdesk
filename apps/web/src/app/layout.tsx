import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Providers } from "@/components/providers";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "botdesk", template: "%s · botdesk" },
  applicationName: "botdesk",
  appleWebApp: { title: "BotDesk", statusBarStyle: "default" }, // on an iPhone's home screen (ADR 0048)
  description: "A team of AI bots that shows its work. They do jobs in your apps, ask before anything risky, and show what was checked. Free and open source, on the AI you already pay for.",
};

export const viewport: Viewport = {
  // The page reaches under a phone's notch and home bar; `py-safe` and the body's sides keep things clear of them.
  viewportFit: "cover",
  // Android: the keyboard makes the page shorter, so what's at its bottom stays above the keys (iOS scrolls instead).
  interactiveWidget: "resizes-content",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#0a0a0a" },
  ],
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // next-themes adds the "dark" class before React loads, so the html attributes differ on purpose.
    <html lang="en" suppressHydrationWarning className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="h-full">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
