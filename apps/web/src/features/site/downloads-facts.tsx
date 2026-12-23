import type { ReactNode } from "react";

/** What the app is, in three facts a visitor asks before installing anything. */
const FACTS: { title: string; body: ReactNode }[] = [
  {
    title: "It opens your BotDesk",
    body: (
      <>
        The app shows BotDesk at <span className="whitespace-nowrap">botdesk-team.vercel.app</span>: the same account and the same
        screens as in your browser.
      </>
    ),
  },
  {
    title: "Your bots keep working",
    body: "Close the window and BotDesk waits in the tray (the menu bar on a Mac), so notifications still arrive. Bots on an API key work on the server, also when this computer is off. Bots on your own Claude Code, Codex or OpenCode need it on; their work waits until it is.",
  },
  {
    title: "Free, like the rest of BotDesk",
    body: "No paid plans and no trial. The app is open source (MIT), and its code is with the rest of BotDesk on GitHub.",
  },
];

/** /downloads: the three facts, side by side between rules on wide screens, one under another on a phone. */
export function DownloadsFacts() {
  return (
    <section aria-labelledby="facts-title" className="py-20 sm:py-28">
      <div className="mx-auto max-w-[1200px] px-6 sm:px-8">
        <h2 id="facts-title" className="text-[30px] leading-tight font-extrabold tracking-[-0.03em] sm:text-[36px]">
          About the app
        </h2>
        <dl className="mt-10 grid divide-y divide-(--site-line) border-y border-(--site-line) md:grid-cols-3 md:divide-x md:divide-y-0">
          {FACTS.map((fact) => (
            <div key={fact.title} className="py-8 md:px-8 md:py-10 md:first:pl-0 md:last:pr-0">
              <dt className="text-[20px] leading-snug font-bold tracking-[-0.01em]">{fact.title}</dt>
              <dd className="mt-3 max-w-[42ch] text-[16px] leading-relaxed text-(--site-muted)">{fact.body}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}
