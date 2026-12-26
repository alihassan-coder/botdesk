import type { Bot, BotStatus, Routine, Thread } from "@/data/types";
import { directChat } from "./direct-chat";

/** "Good morning" before noon, "Good afternoon" until 6 pm, then "Good evening". */
export function greeting(hour: number): string {
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

/** The first word of a name, for a friendly greeting ("Ali" from "Ali Hassan"). */
export const firstName = (name: string) => name.trim().split(/\s+/)[0] ?? "";

/** What a bot is doing, in a word or two. */
export function statusWord(status: BotStatus): string {
  switch (status) {
    case "working":
      return "Working";
    case "waiting-approval":
      return "Waiting for approval";
    case "sleeping":
      return "Asleep";
    case "error":
      return "Needs a look";
    default:
      return "Ready";
  }
}

/** The routines that will run next: switched on, with a time, soonest first. */
export function upcomingRoutines(routines: Routine[], limit = 3): Routine[] {
  return routines
    .filter((r) => r.enabled && r.nextRunAt)
    .sort((a, b) => (a.nextRunAt ?? "").localeCompare(b.nextRunAt ?? ""))
    .slice(0, limit);
}

/** Each bot with its direct chat, the busiest first: waiting on you, working, unread, then most recent. */
export function botsWithChats(bots: Bot[], threads: Thread[]): { bot: Bot; chat?: Thread }[] {
  const rank = (status: BotStatus) => (status === "waiting-approval" ? 0 : status === "working" ? 1 : 2);
  return bots
    .map((bot) => ({ bot, chat: directChat(threads, bot.id) }))
    .sort(
      (a, b) =>
        rank(a.bot.status) - rank(b.bot.status) ||
        (b.chat?.unread ?? 0) - (a.chat?.unread ?? 0) ||
        (b.chat?.lastMessageAt ?? "").localeCompare(a.chat?.lastMessageAt ?? ""),
    );
}
