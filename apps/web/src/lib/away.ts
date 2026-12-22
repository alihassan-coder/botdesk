import type { Approval, AwayReport } from "@/data/types";
import { pluralize } from "@/lib/format";

/** The headline's numbers. `needsYou` counts what still waits, so it goes down as you decide. */
export interface AwayCounts {
  done: number;
  answered: number;
  failed: number;
  needsYou: number;
}

export function awayCounts(report: AwayReport, approvals: Approval[]): AwayCounts {
  const waiting = approvals.filter((a) => a.status === "pending" && report.approvalIds.includes(a.id)).length;
  return { ...report.counts, needsYou: waiting + report.checks.length };
}

/** "4 done, 1 needs you". The daily email's subject (`away_email.headline`) says the same. */
export function awayHeadline({ done, answered, failed, needsYou }: AwayCounts): string {
  return [
    done > 0 && `${done} done`,
    answered > 0 && `${answered} answered`,
    failed > 0 && `${failed} didn't work`,
    needsYou > 0 && `${needsYou} ${needsYou === 1 ? "needs" : "need"} you`,
  ]
    .filter(Boolean)
    .join(", ");
}

/**
 * How much of Home the report takes. "nothing": one calm line. "quiet": only answers, which you read in
 * their chats, so it starts folded. "full": work done, something that failed, or something that needs you.
 */
export function awaySize({ done, answered, failed, needsYou }: AwayCounts): "nothing" | "quiet" | "full" {
  if (done + failed + needsYou > 0) return "full";
  return answered > 0 ? "quiet" : "nothing";
}

const MINUTE = 60_000;
const JUST_NOW = 5 * MINUTE;

/** Nothing (more) for you, in words: you just decided what there was, you were here a moment ago, or it's been a while. */
export function nothingNew(report: Pick<AwayReport, "since" | "until" | "approvalIds">): string {
  if (report.approvalIds.length > 0 || Date.parse(report.until) - Date.parse(report.since) < JUST_NOW) return "You're all caught up.";
  return `All quiet: nothing new in the ${awayFor(report)} since you were last here.`;
}

/** "8 hours", "2 days": how long the report covers. */
export function awayFor({ since, until }: Pick<AwayReport, "since" | "until">): string {
  const minutes = Math.max(1, Math.round((Date.parse(until) - Date.parse(since)) / MINUTE));
  if (minutes < 60) return pluralize(minutes, "minute");
  if (minutes < 48 * 60) return pluralize(Math.round(minutes / 60), "hour");
  return pluralize(Math.round(minutes / (24 * 60)), "day");
}

/** What "Make this a routine" opens: the new-routine form, filled in. */
export function routineLink({ botId, name, instructions }: { botId: string; name: string; instructions: string }): string {
  return `/routines/new?${new URLSearchParams({ botId, name, instructions })}`;
}

/*
 * The daily email's time is kept as a minute of the day in UTC and shown on your own clock. Offsets are
 * `Date.getTimezoneOffset()`: minutes UTC is ahead of you (-300 in Karachi). When your clocks change for
 * summer, the email comes an hour earlier or later until you pick the time again.
 */
const DAY = 24 * 60;
const wrap = (minute: number) => ((minute % DAY) + DAY) % DAY;

/** "08:00" on your clock → the minute of the day in UTC. */
export function toUtcMinute(time: string, offset: number): number {
  const [hours, minutes] = time.split(":").map(Number);
  return wrap(hours * 60 + minutes + offset);
}

/** A minute of the day in UTC → "08:00" on your clock. */
export function fromUtcMinute(minute: number, offset: number): string {
  const local = wrap(minute - offset);
  return `${String(Math.floor(local / 60)).padStart(2, "0")}:${String(local % 60).padStart(2, "0")}`;
}
