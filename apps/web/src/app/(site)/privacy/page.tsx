import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { legalPagesOn } from "@/features/site/legal";
import { PrivacyPage } from "@/features/site/privacy-page";

export const metadata: Metadata = {
  title: "Privacy policy",
  description: "What data BotDesk at botdesk-team.vercel.app keeps, why, and who else handles it.",
};

/** `/privacy`: the privacy policy for the hosted BotDesk. Public, like the landing page, when this server shows legal pages. */
export default function Page() {
  if (!legalPagesOn()) notFound(); // a self-hosted server without its own terms (features/site/legal.ts)
  return <PrivacyPage />;
}
