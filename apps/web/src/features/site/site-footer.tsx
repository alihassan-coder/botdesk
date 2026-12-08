import Link from "next/link";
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
 * The page's last word: what BotDesk is in one line, where everything lives, and the logo as big
 * as the page, with the team living in its letters (they watch the pointer and react to a hover).
 */
export function SiteFooter() {
  return (
    <footer className="overflow-hidden border-t border-(--site-line)">
      <div className="mx-auto max-w-[1200px] px-6 pt-20 pb-6 sm:px-8 sm:pt-28 sm:pb-8">
        <div className="grid gap-x-12 gap-y-14 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <p className="text-[32px] leading-[1.05] font-extrabold tracking-[-0.03em] sm:text-[40px]">
              Your AI team.
              <br />
              Always on.
            </p>
            <p className="mt-4 max-w-[38ch] text-[17px] leading-relaxed text-(--site-muted)">
              Free and open source. Bring your own AI key and keep your data on your own server.
            </p>
            <TryDemoButton className={`${CTA.onGround.primary} mt-7`} />
          </div>

          <nav aria-label="Footer" className="grid grid-cols-2 gap-x-8 gap-y-10 sm:grid-cols-3 lg:col-span-7">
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

        <LivingWordmark className="mt-20 sm:mt-28" />
      </div>
    </footer>
  );
}
