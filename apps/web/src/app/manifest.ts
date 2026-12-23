import type { MetadataRoute } from "next";

/** What a phone or computer needs to put BotDesk on the home screen as an app of its own (ADR 0048). */
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "BotDesk",
    short_name: "BotDesk",
    description: "Your AI team: it works in your apps and asks before anything risky.",
    start_url: "/home",
    scope: "/",
    display: "standalone",
    background_color: "#ffffff",
    theme_color: "#ffffff",
    icons: [
      { src: "/icons/app-icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/app-icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icons/app-icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
    shortcuts: [{ name: "Approvals", url: "/approvals" }],
  };
}
