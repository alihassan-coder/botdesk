import { AwayDesk } from "./away-desk";

/** While you're away: the one night-coloured band, because here dark means night. */
export function AwaySection() {
  return (
    <section aria-labelledby="away-title" className="site-night py-24 sm:py-32">
      <div className="mx-auto grid max-w-[1200px] items-end gap-x-14 gap-y-12 px-4 sm:px-8 lg:grid-cols-12">
        <div className="lg:order-last lg:col-span-5 lg:self-center max-sm:px-2">
          <h2 id="away-title" className="site-heading">
            Come back to what was really done.
          </h2>
          <p className="site-body mt-6 max-w-[46ch] text-(--site-muted)">
            Give a bot a routine: every morning, say, or whenever an email comes in. When you&apos;re back, one list says what&apos;s
            done, what didn&apos;t work and what needs you.
          </p>
          <p className="site-body mt-4 max-w-[46ch] text-(--site-muted)">
            The list comes from what the bots&apos; tools recorded, never from what a bot says it did.
          </p>
        </div>
        <div className="lg:col-span-7">
          <AwayDesk />
        </div>
      </div>
    </section>
  );
}
