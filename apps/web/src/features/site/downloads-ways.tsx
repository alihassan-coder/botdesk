import { Globe, type LucideIcon, Monitor, Server, Smartphone } from "lucide-react";
import { DownloadsTextLink } from "./downloads-text-link";
import { LINKS } from "./links";

interface Way {
  icon: LucideIcon;
  title: string;
  body: string;
  links: { label: string; href: string }[];
  /** A note in place of a link, for a way that isn't here yet. */
  note?: string;
}

/* The phone line holds to the roadmap: the web app works on a phone today, a phone app is still to come. */
const WAYS: Way[] = [
  {
    icon: Globe,
    title: "In your browser",
    body: "Nothing to install: sign in from any browser and your team is there.",
    links: [{ label: "Open BotDesk", href: LINKS.signIn }],
  },
  {
    icon: Monitor,
    title: "On your desktop",
    body: "The app on this page, for Windows, macOS and Linux, with a notification when a bot needs you.",
    links: [{ label: "Pick your system", href: "#systems" }],
  },
  {
    icon: Server,
    title: "On your own server",
    body: "Run BotDesk on a server you control, with your own database and your own AI key.",
    links: [
      { label: "Read the self-hosting guide", href: LINKS.selfHosting },
      { label: "Build the desktop app for it", href: LINKS.desktopOwnServer },
    ],
  },
  {
    icon: Smartphone,
    title: "On your phone",
    body: "BotDesk works in your phone's browser.",
    links: [],
    note: "A phone app comes later.",
  },
];

/** /downloads: the other places BotDesk opens, so the desktop app reads as one way among several. */
export function DownloadsWays() {
  return (
    <section aria-labelledby="ways-title" className="bg-(--site-sunken) py-20 sm:py-28">
      <div className="mx-auto max-w-[1200px] px-6 sm:px-8">
        <h2 id="ways-title" className="text-[30px] leading-tight font-extrabold tracking-[-0.03em] sm:text-[36px]">
          More ways to use BotDesk
        </h2>
        <ul className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {WAYS.map(({ icon: Icon, title, body, links, note }) => (
            <li key={title} className="flex gap-4 rounded-2xl border border-(--site-line) bg-(--site-panel) p-5 sm:flex-col sm:gap-6 sm:p-6">
              <span aria-hidden className="grid size-11 shrink-0 place-items-center rounded-xl bg-(--site-sunken)">
                <Icon className="size-5 text-(--site-ink)" strokeWidth={1.75} />
              </span>
              <div className="flex min-w-0 flex-1 flex-col">
                <h3 className="text-[19px] leading-snug font-bold tracking-[-0.01em]">{title}</h3>
                <p className="mt-2 text-[15px] leading-relaxed text-(--site-muted)">{body}</p>
                <div className="mt-auto flex flex-col items-start pt-3 text-[15px] sm:pt-4">
                  {links.map(({ label, href }) => (
                    <DownloadsTextLink key={label} href={href}>
                      {label}
                    </DownloadsTextLink>
                  ))}
                  {note && <p className="flex min-h-11 items-center font-medium">{note}</p>}
                </div>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
