import type { DesktopRelease } from "@/lib/desktop-release";
import { AiSection } from "./ai-section";
import { AwaySection } from "./away-section";
import { CloseSection } from "./close-section";
import { Hero } from "./hero";
import { QuestionsSection } from "./questions-section";
import { SiteFooter } from "./site-footer";
import { SiteHeader } from "./site-header";
import { TeamSection } from "./team-section";
import { TrustSection } from "./trust-section";

/**
 * BotDesk's public landing page (/), in the order of docs/design/landing/plan.md. One idea, "a team of
 * AI bots that shows its work": a job from question to receipt, how a bot earns trust, the team, the
 * morning after, your own AI, questions, and the page's receipt for itself. `release` is the newest
 * desktop release, for the download.
 */
export function LandingPage({ release }: { release: DesktopRelease | null }) {
  return (
    <>
      <SiteHeader />
      <main>
        <Hero />
        <TrustSection />
        <TeamSection />
        <AwaySection />
        <AiSection release={release} />
        <QuestionsSection />
        <CloseSection />
      </main>
      <SiteFooter />
    </>
  );
}
