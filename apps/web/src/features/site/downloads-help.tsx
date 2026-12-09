import { Bug, History, type LucideIcon } from "lucide-react";
import { LINKS } from "./links";

const HELP: { icon: LucideIcon; label: string; detail: string; href: string }[] = [
  { icon: History, label: "All releases on GitHub", detail: "Every version, with its notes and files.", href: LINKS.releases },
  { icon: Bug, label: "Report a problem", detail: "Tell us on GitHub what went wrong.", href: LINKS.issues },
];

/** The foot of /downloads: older versions, and where to go when something doesn't work. */
export function DownloadsHelp() {
  return (
    <nav aria-label="Releases and help" className="border-t border-(--site-line)">
      <ul className="mx-auto grid max-w-[1200px] px-6 sm:grid-cols-2 sm:px-8">
        {HELP.map(({ icon: Icon, label, detail, href }, i) => (
          <li key={label} className="border-(--site-line) not-first:border-t sm:not-first:border-t-0 sm:not-first:border-l sm:not-first:pl-8">
            <a href={href} aria-label={label} aria-describedby={`help-${i}`} className="group/help flex items-start gap-4 py-8 sm:pr-8">
              <span aria-hidden className="grid size-11 shrink-0 place-items-center rounded-xl bg-(--site-sunken)">
                <Icon className="size-5 text-(--site-ink)" strokeWidth={1.75} />
              </span>
              <span className="min-w-0">
                <span className="block text-[17px] leading-snug font-semibold underline decoration-(--site-ink)/35 group-hover/help:decoration-(--site-ink)">
                  {label}
                </span>
                <span id={`help-${i}`} className="mt-1 block text-[15px] text-(--site-muted)">
                  {detail}
                </span>
              </span>
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
