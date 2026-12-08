import { ApprovalsSection } from "./approvals-section";
import { AwaySection } from "./away-section";
import { CloseSection } from "./close-section";
import { Hero } from "./hero";
import { OwnSection } from "./own-section";
import { QuestionsSection } from "./questions-section";
import { SiteFooter } from "./site-footer";
import { SiteHeader } from "./site-header";
import { TeamSection } from "./team-section";

/**
 * BotDesk's public landing page (/about), in the order of docs/design/landing/plan.md:
 * what it is and the team at work, approvals, the team, nights, ownership, questions, try it.
 */
export function LandingPage() {
  return (
    <>
      <SiteHeader />
      <main>
        <Hero />
        <ApprovalsSection />
        <TeamSection />
        <AwaySection />
        <OwnSection />
        <QuestionsSection />
        <CloseSection />
      </main>
      <SiteFooter />
    </>
  );
}
