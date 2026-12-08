import { Outfit } from "next/font/google";
import "@/features/site/site.css";

/* Outfit is the wordmark's face: the public pages speak in it; product UI inside them stays Geist. */
const outfit = Outfit({ variable: "--font-outfit", subsets: ["latin"] });

/** Public pages for people who haven't signed in (the landing page). No auth gate, no app shell. */
export default function SiteLayout({ children }: LayoutProps<"/">) {
  return <div className={`site ${outfit.variable} min-h-svh`}>{children}</div>;
}
