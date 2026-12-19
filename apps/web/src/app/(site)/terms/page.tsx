import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { legalPagesOn } from "@/features/site/legal";
import { TermsPage } from "@/features/site/terms-page";

export const metadata: Metadata = {
  title: "Terms of service",
  description: "The rules for using BotDesk at botdesk-team.vercel.app, in plain words.",
};

/** `/terms`: the terms of service for the hosted BotDesk. Public, like the landing page, when this server shows legal pages. */
export default function Page() {
  if (!legalPagesOn()) notFound(); // a self-hosted server without its own terms (features/site/legal.ts)
  return <TermsPage />;
}
