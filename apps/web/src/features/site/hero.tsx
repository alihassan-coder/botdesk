import Link from "next/link";
import { Button } from "@/components/ui/button";
import { CTA } from "./cta";
import { JobScene } from "./job-scene";
import { LINKS } from "./links";
import { OnlineStop } from "./online-stop";
import { TryDemoButton } from "./try-demo-button";

/** The first screen: what BotDesk is, the way in, and one job from the question to its receipt. */
export function Hero() {
  return (
    <section aria-labelledby="hero-title" className="site-field pb-16 sm:pb-24 lg:pb-44">
      <div className="mx-auto max-w-[1200px] px-4 pt-6 sm:px-8 sm:pt-9">
        <h1 id="hero-title" className="site-display max-sm:px-2">
          A team of AI bots that shows its work
          <OnlineStop />
        </h1>
        <JobScene>
          <div className="mt-6 max-w-[35rem] pb-10 max-sm:px-2 sm:mt-7 lg:pb-12">
            <p className="site-lead text-(--site-field-muted)">
              Give them a job. They split it up and ask you before anything risky. Under the result is a receipt: what BotDesk looked
              up and confirmed, and what it couldn&apos;t.
            </p>
            <div className="mt-6 flex flex-col gap-3 sm:flex-row">
              <TryDemoButton className={CTA.onField.primary} />
              <Button asChild variant="outline" className={CTA.onField.secondary}>
                <Link href={LINKS.signUp}>Create an account</Link>
              </Button>
            </div>
            <p className="mt-4 text-[15px] text-pretty text-(--site-field-muted)">
              The demo needs no account. BotDesk is free, and runs on the AI you already pay for.
            </p>
          </div>
        </JobScene>
      </div>
    </section>
  );
}
