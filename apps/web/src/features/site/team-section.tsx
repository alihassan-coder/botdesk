import { BotCharacter, type Mood } from "@botdesk/characters";
import { cn } from "@/lib/utils";
import { MOOD_LABEL, TEAM, type SiteBot } from "./team";

/*
 * The demo team in one line-up, at different sizes, Chief the largest. Between them they show
 * every status, so the page needs no separate key. They watch the pointer and react to a hover.
 * Widths: [phones, tablets, desktop]; on phones Chief stands across both columns.
 */
const LINEUP: { bot: SiteBot; mood: Mood; line: string; width: string; place?: string }[] = [
  { bot: TEAM.chief, mood: "working", line: "Handing out 3 tasks", width: "w-40 md:w-[17vw] lg:w-52", place: "col-span-2 md:col-span-1 md:order-3" },
  { bot: TEAM.researcher, mood: "thinking", line: "Reading about Globex", width: "w-24 md:w-[11.5vw] lg:w-32", place: "md:order-1" },
  { bot: TEAM.inbox, mood: "approval", line: "2 replies waiting for you", width: "w-[104px] md:w-[13vw] lg:w-36", place: "md:order-2" },
  { bot: TEAM.sales, mood: "ready", line: "Next run tonight at 11 PM", width: "w-[88px] md:w-[10.5vw] lg:w-[120px]", place: "md:order-4" },
  { bot: TEAM.expenses, mood: "done", line: "Filed 9 receipts today", width: "w-[100px] md:w-[12vw] lg:w-[136px]", place: "md:order-5" },
  { bot: TEAM.bugs, mood: "attention", line: "Lost access to staging", width: "w-20 md:w-[9.5vw] lg:w-28", place: "md:order-6" },
];

export function TeamSection() {
  return (
    <section aria-labelledby="team-title" className="bg-(--site-sunken) py-24 sm:py-32">
      <div className="mx-auto max-w-[1200px] px-6 sm:px-8">
        <div className="grid gap-x-12 gap-y-6 lg:grid-cols-12">
          <h2 id="team-title" className="site-heading lg:col-span-6">
            A teammate for each kind of work.
          </h2>
          <p className="site-body max-w-[52ch] text-(--site-muted) lg:col-span-6 lg:pt-2">
            Each bot has a job, its own instructions, a model and a monthly budget. Hire a ready-made bot from the Marketplace, or
            describe a new one in a few sentences.
          </p>
        </div>

        <ul className="mt-16 grid grid-cols-2 gap-x-4 sm:mt-24 md:grid-cols-6 md:gap-x-0">
          {LINEUP.map(({ bot, mood, line, width, place }) => (
            <li key={bot.name} className={cn("row-span-2 grid grid-rows-subgrid text-center", place)}>
              {/* The floor they all stand on. */}
              <div className="flex items-end justify-center border-b border-(--site-line)">
                <BotCharacter shape={bot.shape} color={bot.color} mood={mood} track reacts className={cn("block h-auto overflow-visible", width)} />
              </div>
              <div className="px-2 pt-5 pb-12 md:pb-0">
                <p className="text-[17px] leading-tight font-semibold">{bot.name}</p>
                <p className="mt-0.5 text-[15px] text-(--site-muted)">{bot.role}</p>
                <p className="mt-3 text-[15px] leading-snug">
                  <span className="font-medium">{MOOD_LABEL[mood]}</span>
                  <span className="block text-(--site-muted)">{line}</span>
                </p>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
