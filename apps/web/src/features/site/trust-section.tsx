import { TrustDemo } from "./trust-demo";

/** Asks first, earns freedom, loses it: the words beside a bot the visitor can judge. */
export function TrustSection() {
  return (
    <section aria-labelledby="trust-title" className="pt-20 pb-24 sm:pt-24 sm:pb-32">
      <div className="mx-auto grid max-w-[1200px] items-end gap-x-14 gap-y-10 px-4 sm:px-8 lg:grid-cols-12">
        <div className="max-sm:px-2 lg:col-span-5 lg:self-center">
          <h2 id="trust-title" className="site-heading">
            Treat it like a new hire.
          </h2>
          <p className="site-body mt-6 max-w-[46ch] text-(--site-muted)">
            A new bot asks before it changes or sends anything in your apps. Say yes to the same small job five times, over at least
            two days, and it may ask to do that one alone.
          </p>
          <p className="site-body mt-4 max-w-[46ch] text-(--site-muted)">Change a single one, and it goes back to asking. Try it.</p>
        </div>
        <div className="lg:col-span-7">
          <TrustDemo />
        </div>
      </div>
    </section>
  );
}
