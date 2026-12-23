import Link from "next/link";
import type { ReactNode } from "react";
import { SiteFooter } from "./site-footer";
import { SiteHeader } from "./site-header";

/** When the Terms and Privacy text last changed. Change it with the text. */
export const LEGAL_UPDATED = "23 December 2026";

export type LegalSection = { id: string; title: string; body: ReactNode };

type LegalPageProps = {
  title: string;
  /** One sentence under the title: what this page covers. */
  intro: string;
  /** The date the text last changed, written out ("8 December 2026"). */
  updated: string;
  /** The few points a reader needs if they read nothing else. */
  summary: string[];
  sections: LegalSection[];
  /** The other legal page, linked at the end. */
  other: { href: string; label: string };
};

/** A link inside legal text: the accent colour, underlined, so it reads as a link without a hover. */
export const LEGAL_LINK = "font-medium text-(--site-accent) underline underline-offset-3 hover:no-underline";

/**
 * A page of legal text (Terms, Privacy) in the site's look: the field band with the title, then
 * the text with a list of its sections beside it on wide screens.
 */
export function LegalPage({ title, intro, updated, summary, sections, other }: LegalPageProps) {
  return (
    <>
      <SiteHeader />
      <main>
        <div className="site-field">
          <div className="mx-auto max-w-[1200px] px-6 pt-10 pb-16 sm:px-8 sm:pt-14 sm:pb-20">
            <h1 className="site-heading">{title}</h1>
            <p className="mt-5 max-w-[52ch] text-[19px] leading-relaxed text-(--site-field-muted)">{intro}</p>
            <p className="mt-6 text-[15px] text-(--site-field-muted)">Last updated {updated}</p>
          </div>
        </div>

        <div className="mx-auto grid max-w-[1200px] gap-x-12 gap-y-10 px-6 py-16 sm:px-8 sm:py-20 lg:grid-cols-12">
          <nav aria-label="On this page" className="lg:col-span-4">
            <div className="lg:sticky lg:top-8">
              <h2 className="text-[15px] font-semibold">On this page</h2>
              <ol className="mt-3 flex flex-col">
                {sections.map((section) => (
                  <li key={section.id}>
                    <a
                      href={`#${section.id}`}
                      className="site-underline inline-flex min-h-11 items-center text-[16px] text-(--site-muted) hover:text-(--site-ink) sm:min-h-9"
                    >
                      {section.title}
                    </a>
                  </li>
                ))}
              </ol>
            </div>
          </nav>

          <article className="max-w-[68ch] text-[17px] leading-[1.7] lg:col-span-8 [&_li]:mt-2 [&_p]:mt-4 [&_ul]:mt-4 [&_ul]:list-disc [&_ul]:pl-6">
            <section aria-labelledby="summary-title" className="rounded-2xl bg-(--site-sunken) p-6 sm:p-8">
              <h2 id="summary-title" className="text-[21px] font-bold tracking-[-0.01em]">
                The short version
              </h2>
              <ul>
                {summary.map((point) => (
                  <li key={point}>{point}</li>
                ))}
              </ul>
            </section>

            {sections.map((section) => (
              <section key={section.id} id={section.id} aria-labelledby={`${section.id}-title`} className="mt-14 scroll-mt-8">
                <h2 id={`${section.id}-title`} className="text-[24px] leading-tight font-bold tracking-[-0.015em]">
                  {section.title}
                </h2>
                {section.body}
              </section>
            ))}

            <p className="mt-14 border-t border-(--site-line) pt-6 text-(--site-muted)">
              See also our{" "}
              <Link href={other.href} className={LEGAL_LINK}>
                {other.label}
              </Link>
              .
            </p>
          </article>
        </div>
      </main>
      <SiteFooter />
    </>
  );
}
