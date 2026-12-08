import { ApprovalsSection } from "./approvals-section";
import { AppsBand } from "./apps-band";
import { AwaySection } from "./away-section";
import { CloseSection } from "./close-section";
import { Hero } from "./hero";
import { MakerSection } from "./maker-section";
import { OwnSection } from "./own-section";
import { QuestionsSection } from "./questions-section";
import { SiteFooter } from "./site-footer";
import { SiteHeader } from "./site-header";
import { TeamSection } from "./team-section";

/**
 * BotDesk's public landing page (/), in the order of docs/design/landing/plan.md:
 * what it is and the team at work, the apps, approvals, the team, make your own, nights, ownership,
 * questions, try it.
 */
export function LandingPage() {
  return (
    <>
      <SiteHeader />
      <main>
        <Hero />
        <AppsBand />
        <ApprovalsSection />
        <TeamSection />
        <MakerSection />
        <AwaySection />
        <OwnSection />
        <QuestionsSection />
        <CloseSection />
      </main>
      <SiteFooter />
    </>
  );
}
