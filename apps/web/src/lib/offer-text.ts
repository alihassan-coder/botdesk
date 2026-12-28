import type { Offer, Routine, SecurityLevel } from "@/data/types";
import { dayKey } from "./days";
import { formatClockTime } from "./format";
import { localAgentName } from "./local-agents";
import { describeCron, fromCron } from "./schedule";

/** The words for a bot's offer to do by itself what you keep asking for (ADR 0065). Pure: callers pass `now`. */

const DAY = 86_400_000;
const COUNT = ["", "once", "two", "three", "four"];
/** Asked within so many minutes after the routine's time, it was "at about" that time. */
const ABOUT = 45;
const MOST_NAMED = 5;

const list = (items: string[]) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`);

/** "A, B and C", or the first few "and 4 more". */
const firstOf = (items: string[]) => list(items.length > MOST_NAMED ? [...items.slice(0, MOST_NAMED), `${items.length - MOST_NAMED} more`] : items);

/** A routine's schedule inside a sentence: "every weekday at 9 AM", "every Friday at 5 PM". */
export function everyWords(cron: string): string {
  const words = describeCron(cron).replace(/^Weekdays/, "Every weekday");
  return words.charAt(0).toLowerCase() + words.slice(1);
}

const minuteOfDay = (iso: string, timeZone: string) => {
  const [hour, minute] = new Date(iso).toLocaleTimeString("en-GB", { timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).split(":").map(Number);
  return hour * 60 + minute;
};

/** "at about 9 AM", or "between 9:05 AM and 11:40 AM" when they were further apart. */
function atWhatTime({ askedAt, cron, timezone }: Offer): string {
  const schedule = fromCron(cron);
  const byClock = askedAt.toSorted((a, b) => minuteOfDay(a, timezone) - minuteOfDay(b, timezone));
  const [first, last] = [byClock[0], byClock.at(-1)!];
  const [hour, minute] = "time" in schedule ? schedule.time.split(":").map(Number) : [0, 0];
  if (minuteOfDay(last, timezone) - (hour * 60 + minute) > ABOUT) return `between ${formatClockTime(first, timezone)} and ${formatClockTime(last, timezone)}`;
  return `at about ${describeCron(cron).split(" at ")[1]}`;
}

/** "on Wednesday, Thursday and today"; once that's a while ago, "on December 16, 17 and 18". */
function onWhichDays({ askedAt, timezone }: Offer, now: number): string {
  const day = (iso: string, how: Intl.DateTimeFormatOptions) => new Date(iso).toLocaleDateString("en-US", { timeZone: timezone, ...how });
  if (now - Date.parse(askedAt[0]) < 6 * DAY) {
    return list(askedAt.map((iso) => (dayKey(iso, timezone) === dayKey(now, timezone) ? "today" : day(iso, { weekday: "long" }))));
  }
  let month = "";
  return list(askedAt.map((iso) => {
    const its = day(iso, { month: "long" });
    const words = its === month ? day(iso, { day: "numeric" }) : `${its} ${day(iso, { day: "numeric" })}`;
    month = its;
    return words;
  }));
}

/** What the bot noticed: "You asked this on Wednesday, Thursday and today, at about 9 AM." */
export function whatItNoticed(offer: Offer, now: number): string {
  const schedule = fromCron(offer.cron);
  const when = schedule.kind === "weekly" ? `${COUNT[offer.askedAt.length] ?? offer.askedAt.length} ${schedule.day}s in a row` : `on ${onWhichDays(offer, now)}`;
  return `You asked this ${when}, ${atWhatTime(offer)}.`;
}

type WhatIsTrue = Pick<Offer, "securityLevel" | "withoutAsking" | "teammates" | "otherTeammates" | "computerAgent">;

/** What the bot and the teammates it asks will do without asking you, and whether it needs your computer: as the API says it is for this bot and you. */
export function whatStaysTrue({ securityLevel, withoutAsking, teammates, otherTeammates, computerAgent }: WhatIsTrue): string {
  const does = (who: string, what: string[]) => `${who} does this without asking: ${firstOf(what)}.`;
  const itsTeammates = [
    ...teammates.map((each) => does(`Its teammate ${each.name}`, each.withoutAsking)),
    // Nobody knows which one it asks tomorrow, so the card doesn't say that you're asked first.
    ...(otherTeammates ? [`${teammates.length > 0 ? "Any other" : "A"} teammate it asks follows its own rules and may not ask you first.`] : []),
  ];
  const allowed = withoutAsking.length > 0;
  const may: Record<SecurityLevel, () => string[]> = {
    "read-only": () => ["It only looks things up: it changes and sends nothing."],
    "ask-before-acting": () => [
      ...(allowed ? [does("It", withoutAsking)] : []),
      ...itsTeammates,
      otherTeammates ? `${allowed ? "Anything else" : "What"} it sends or changes itself waits for your yes.`
        : teammates.length > 0 ? "You're asked before anything else they send or change."
        : allowed ? "It asks you before anything else it sends or changes."
        : "It asks you before it sends or changes anything in your apps.",
    ],
    autonomous: () => [
      "It does this without asking: send and change things in your apps.",
      ...(allowed ? [`You always allowed this too: ${firstOf(withoutAsking)}.`] : []),
      "It asks you before it spends, deletes or uses a login, and before it sends anything once it has read something from outside.",
      ...itsTeammates,
    ],
    "full-access": () => ["It does everything without asking: it sends, spends and deletes by itself."],
  };
  const says = may[securityLevel]();
  if (computerAgent) says.push(`It works through ${localAgentName(computerAgent)} on your computer, so it can only start while that computer is on.`);
  return says.join(" ");
}

/** The routines you have with this bot, by name and time: only you can see that one of them does this already. */
export function whatYouHave(routines: Pick<Routine, "name" | "cron" | "timezone" | "schedule" | "enabled">[], botName: string, timezone: string): string {
  if (routines.length === 0) return "";
  const when = ({ cron, timezone: zone = timezone, schedule, enabled }: (typeof routines)[number]) => {
    if (!enabled) return "off";
    const itsTime = zone === timezone ? "" : `, ${zone.split("/").at(-1)?.replaceAll("_", " ")} time`;
    return (cron ? everyWords(cron) : schedule) + itsTime;
  };
  const named = routines.toSorted((a, b) => Number(b.enabled) - Number(a.enabled)).map((each) => `“${each.name}” (${when(each)})`);
  return `You already have ${named.length === 1 ? "a routine" : `${named.length} routines`} with ${botName}: ${firstOf(named)}.`;
}

/** What became of it: the line under the words once it's answered. `routine`: what a yes made, as it is now. */
export function offerOutcome(offer: Offer, botName: string, routine: Pick<Routine, "cron" | "schedule" | "enabled"> | undefined): string {
  if (offer.status === "declined") return `${botName} waits for you to ask, and won't offer this again.`;
  if (!offer.routineId) return `You said yes. The routine was deleted since, so ${botName} waits for you to ask.`;
  if (!routine) return `${botName} does this by itself now.`;
  if (!routine.enabled) return `This is a routine now, but it's switched off.`;
  return `${botName} does this by itself now, ${everyWords(routine.cron ?? offer.cron)}.`;
}

/** The routine form, filled in from an offer. `threadId`: the chat to come back to. */
export const changeItFirstPath = (offerId: string, threadId: string) => `/routines/new?${new URLSearchParams({ offer: offerId, chat: threadId })}`;
