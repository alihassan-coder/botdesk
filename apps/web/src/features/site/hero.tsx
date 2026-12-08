import Link from "next/link";
import { Button } from "@/components/ui/button";
import { CTA } from "./cta";
import { HandoffScene } from "./handoff-scene";
import { LINKS } from "./links";
import { OnlineStop } from "./online-stop";
import { TryDemoButton } from "./try-demo-button";

/** The first screen: what BotDesk is, the two ways in, and the team handing off a real task. */
export function Hero() {
  return (
    <section aria-labelledby="hero-title" className="site-field pb-16 sm:pb-24">
      <div className="mx-auto max-w-[1200px] px-6 pt-8 sm:px-8 sm:pt-14">
        <div className="grid gap-x-12 gap-y-8 lg:grid-cols-12 lg:items-end">
          <h1 id="hero-title" className="site-display lg:col-span-7">
            Your mind, multiplied
            <OnlineStop />
          </h1>
          <div className="lg:col-span-5 lg:pb-2">
            <p className="site-lead max-w-[42ch] text-(--site-field-muted)">
              Give a job to your own team of AI bots. They divide the work, use your apps, and ask you before anything risky.
            </p>
            <div className="mt-7 flex flex-col gap-3 sm:flex-row">
              <TryDemoButton className={CTA.onField.primary} />
              <Button asChild variant="outline" className={CTA.onField.secondary}>
                <Link href={LINKS.signUp}>Get started</Link>
              </Button>
            </div>
            <p className="mt-4 text-[15px] text-(--site-field-muted)">Free and open source. The demo needs no account.</p>
          </div>
        </div>
        <HandoffScene className="mt-12 sm:mt-16" />
      </div>
    </section>
  );
}
