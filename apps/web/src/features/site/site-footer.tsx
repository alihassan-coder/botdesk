import { Download } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { CTA } from "./cta";
import { legalPagesOn } from "./legal";
import { LINKS } from "./links";
import { LivingWordmark } from "./living-wordmark";
import { TryDemoButton } from "./try-demo-button";

const REPO_FILE = (path: string) => `${LINKS.github}/blob/main/${path}`;

/** The links, by what a visitor came to do. Headings name the group; no all-caps labels. */
const groups = (): { title: string; links: { label: string; href: string; internal?: boolean }[] }[] => [
  {
    title: "Use it",
    links: [
      { label: "Create an account", href: LINKS.signUp, internal: true },
      { label: "Sign in", href: LINKS.signIn, internal: true },
      { label: "Desktop app", href: LINKS.downloads, internal: true },
      ...(legalPagesOn()
        ? [
            { label: "Terms of service", href: LINKS.terms, internal: true },
            { label: "Privacy policy", href: LINKS.privacy, internal: true },
          ]
        : []),
    ],
  },
  {
    title: "Run it yourself",
    links: [
      { label: "Self-hosting guide", href: LINKS.selfHosting },
      { label: "Docs", href: LINKS.docs },
      { label: "Source on GitHub", href: LINKS.github },
    ],
  },
  {
    title: "Help build it",
    links: [
      { label: "Contributing", href: LINKS.contributing },
      { label: "Code of conduct", href: REPO_FILE("CODE_OF_CONDUCT.md") },
      { label: "Security", href: LINKS.security },
      { label: "MIT license", href: LINKS.license },
    ],
  },
];

/** A footer link: muted, and an underline draws in on hover. Tall enough to tap. */
const LINK = "site-underline inline-flex min-h-11 items-center text-[16px] text-(--site-muted) hover:text-(--site-ink) sm:min-h-9";

/**
 * The page's last word, at night in both themes: what BotDesk is in one line with the two ways in,
 * where everything lives, and the logo as big as the page, lit from below in the brand's blue,
 * with the team living in its letters (they watch the pointer and react to a hover).
 */
export function SiteFooter() {
  return (
    <footer className="site-night site-footer relative overflow-hidden">
      <div className="relative mx-auto max-w-[1200px] px-6 pt-20 sm:px-8 sm:pt-28">
        <div className="grid gap-x-12 gap-y-14 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <p className="text-[34px] leading-[1.02] font-extrabold tracking-[-0.035em] sm:text-[46px]">
              Your AI team,
              <br />
              with receipts<span className="text-(--site-online)">.</span>
            </p>
            <p className="mt-5 max-w-[38ch] text-[17px] leading-relaxed text-(--site-muted)">
              Free and open source, on the AI you already pay for. Run it on your own server if you like.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <TryDemoButton className={CTA.onField.primary} />
              <Button asChild variant="outline" className={CTA.onField.secondary}>
                <Link href={LINKS.downloads}>
                  <Download aria-hidden />
                  Get the desktop app
                </Link>
              </Button>
            </div>
          </div>

          <nav aria-label="Footer" className="grid grid-cols-2 gap-x-8 gap-y-10 sm:grid-cols-3 lg:col-span-7 lg:pt-3">
            {groups().map((group) => (
              <div key={group.title}>
                <h2 className="text-[15px] font-semibold">{group.title}</h2>
                <ul className="mt-3 flex flex-col sm:mt-4 sm:gap-1">
                  {group.links.map(({ label, href, internal }) => (
                    <li key={label}>
                      {internal ? (
                        <Link href={href} className={LINK}>
                          {label}
                        </Link>
                      ) : (
                        <a href={href} className={LINK}>
                          {label}
                        </a>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </nav>
        </div>

        <LivingWordmark className="mt-24 mb-10 sm:mt-32 sm:mb-14" />
      </div>
    </footer>
  );
}
