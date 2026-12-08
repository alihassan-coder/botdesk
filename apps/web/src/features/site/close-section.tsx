import Link from "next/link";
import { BotCharacter, PALETTE } from "@botdesk/characters";
import { Button } from "@/components/ui/button";
import { CTA } from "./cta";
import { LINKS } from "./links";
import { OnlineStop } from "./online-stop";
import { TryDemoButton } from "./try-demo-button";

/** The page closes on the field it opened on: one more way in, and a bot waiting for its first job. */
export function CloseSection() {
  return (
    <section aria-labelledby="close-title" className="site-field overflow-hidden">
      <div className="mx-auto grid max-w-[1200px] items-center gap-x-12 gap-y-12 px-6 py-24 sm:px-8 sm:py-32 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <h2 id="close-title" className="site-display">
            Try it in your browser
            <OnlineStop />
          </h2>
          <p className="site-lead mt-6 max-w-[44ch] text-(--site-field-muted)">
            The demo runs on sample data, right in your browser. No account, no key, nothing to install.
          </p>
          <div className="mt-8 flex flex-col gap-3 sm:flex-row">
            <TryDemoButton className={CTA.onField.primary} />
            <Button asChild variant="outline" className={CTA.onField.secondary}>
              <Link href={LINKS.signUp}>Get started</Link>
            </Button>
          </div>
        </div>
        <div className="flex justify-center lg:col-span-5 lg:justify-end">
          {/* A new bot in Snow, ready and watching: yours, once you give it a job. */}
          <BotCharacter shape="pebble" color={PALETTE.snow.hex} mood="ready" track reacts className="block w-48 overflow-visible sm:w-64 lg:w-80" />
        </div>
      </div>
    </section>
  );
}
