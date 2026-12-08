import { BotdeskLockup } from "@/features/shell/logo";
import { LINKS } from "./links";

const FOOTER_LINKS = [
  ["GitHub", LINKS.github],
  ["Docs", LINKS.docs],
  ["Self-hosting guide", LINKS.selfHosting],
  ["Contributing", LINKS.contributing],
  ["Security", LINKS.security],
] as const;

export function SiteFooter() {
  return (
    <footer className="border-t border-(--site-line)">
      <div className="mx-auto flex max-w-[1200px] flex-col gap-6 px-6 py-12 sm:px-8 md:flex-row md:items-center md:gap-8">
        <BotdeskLockup className="h-6 self-start md:self-auto" />
        <nav aria-label="Project" className="-mx-3 md:mx-0 md:ml-auto">
          <ul className="flex flex-wrap gap-x-1 gap-y-1">
            {FOOTER_LINKS.map(([label, href]) => (
              <li key={label}>
                <a href={href} className="inline-flex h-11 items-center rounded-full px-3 text-[15px] text-(--site-muted) hover:text-(--site-ink) hover:underline">
                  {label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <a href={LINKS.license} className="inline-flex h-11 items-center text-[15px] text-(--site-muted) hover:text-(--site-ink) hover:underline">
          MIT license
        </a>
      </div>
    </footer>
  );
}
