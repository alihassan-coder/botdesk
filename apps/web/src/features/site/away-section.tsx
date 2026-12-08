import { BotCharacter, type Mood } from "@botdesk/characters";
import { Send } from "lucide-react";
import { TEAM, type SiteBot } from "./team";

/* A real order in time, so it's a timeline. */
const NIGHT: { time: string; iso: string; bot: SiteBot; mood: Mood; text: string }[] = [
  { time: "11 PM", iso: "23:00", bot: TEAM.sales, mood: "working", text: "Sales Outbound writes follow-ups for tomorrow's accounts." },
  { time: "2 AM", iso: "02:00", bot: TEAM.bugs, mood: "working", text: "Bug Fixer runs the failing test again." },
  { time: "6 AM", iso: "06:00", bot: TEAM.inbox, mood: "working", text: "Inbox Manager sorts the new email." },
  { time: "8 AM", iso: "08:00", bot: TEAM.chief, mood: "ready", text: "Chief sums up the night in your chat." },
];

const WAITING = ["Send reply to Vicky (Globex)", "Decline vendor demo (Initech)"];

/** While you're away: the one night-coloured band, because here dark means night. */
export function AwaySection() {
  return (
    <section aria-labelledby="away-title" className="site-night py-24 sm:py-32">
      <div className="mx-auto grid max-w-[1200px] gap-x-12 gap-y-14 px-6 sm:px-8 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <h2 id="away-title" className="site-heading">
            It keeps working while you&apos;re away.
          </h2>
          <p className="site-body mt-6 max-w-[48ch] text-(--site-muted)">
            Give a bot a routine and it runs on a schedule, when a new email arrives, or when another app sends it news. In the
            morning, the results wait in your chat.
          </p>
          {/* The night's line (::before) runs behind the bots. */}
          <ol className="relative mt-12 flex flex-col gap-7 before:absolute before:top-5 before:bottom-5 before:left-5 before:w-px before:bg-(--site-line)">
            {NIGHT.map(({ time, iso, bot, mood, text }) => (
              <li key={time} className="relative grid grid-cols-[40px_4.5rem_1fr] items-center gap-x-4">
                <BotCharacter shape={bot.shape} color={bot.color} mood={mood} life={0.4} className="block size-10 overflow-visible" />
                <time dateTime={iso} className="text-[17px] font-semibold tabular-nums">
                  {time}
                </time>
                <p className="text-[16px] leading-snug text-(--site-muted)">{text}</p>
              </li>
            ))}
          </ol>
        </div>

        {/* The 8 AM message, as it looks in the app. */}
        <div className="lg:col-span-7 lg:self-end lg:pl-8">
          <div className="rounded-[24px] border bg-card p-5 font-sans text-[15px] text-card-foreground sm:p-7">
            <div className="flex items-center gap-3 border-b pb-4">
              <BotCharacter shape={TEAM.chief.shape} color={TEAM.chief.color} mood="ready" life={0.4} className="block size-9 overflow-visible" />
              <div className="min-w-0">
                <p className="leading-tight font-medium">Chief</p>
                <p className="text-[13px] text-muted-foreground">Chief of staff</p>
              </div>
              <time dateTime="08:00" className="ml-auto text-[13px] text-muted-foreground">
                8:00 AM
              </time>
            </div>
            <div className="mt-5 w-fit max-w-[52ch] rounded-2xl bg-muted px-4 py-3 leading-relaxed">
              <p>Good morning. While you were away:</p>
              <ul className="mt-2 flex list-disc flex-col gap-1 pl-5 marker:text-muted-foreground">
                <li>Sales Outbound queued 36 drafts. None are sent yet.</li>
                <li>Bug Fixer ran the failing test again. It passes now.</li>
                <li>Inbox Manager sorted the new email.</li>
              </ul>
              <p className="mt-2">Two replies need your approval.</p>
            </div>
            <ul className="mt-4 flex flex-col gap-2">
              {WAITING.map((title) => (
                <li key={title} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-brand/40 px-3.5 py-2.5">
                  <Send className="size-4 text-brand" aria-hidden />
                  <span className="font-medium">{title}</span>
                  <span className="ml-auto text-[13px] text-brand">Needs your approval</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}
