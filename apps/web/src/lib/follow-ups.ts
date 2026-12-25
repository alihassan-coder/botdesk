import type { FollowUp } from "@/data/types";
import { whenWords } from "./days";
import { formatDay } from "./format";

/** Where a follow-up is, in one line: "Comes back on Thursday at 2:00 PM" (ADR 0054). `who`: "Inbox Manager comes back …". */
export function followUpState({ status, dueAt, cameBackAt, reason }: FollowUp, now: number, who?: string): string {
  const comesBack = who ? `${who} comes back` : "Comes back";
  switch (status) {
    case "waiting":
      // The server looks once a minute; one that was due while it was down comes back when it's up.
      return Date.parse(dueAt) > now ? `${comesBack} ${whenWords(dueAt, now)}` : `${comesBack} any moment now`;
    case "came_back":
      return `Came back ${whenWords(cameBackAt ?? dueAt, now)}`;
    case "cancelled":
      return reason ? `Cancelled. ${reason}` : "Cancelled";
    case "missed":
      return `Didn't come back ${whenWords(dueAt, now)}. ${reason ?? ""}`.trim();
  }
}

/** What a check that found nothing leaves behind: this one line, not a message each time. */
export function quietChecks({ quietTimes, cameBackAt }: FollowUp, now: number): string | undefined {
  if (quietTimes === 0) return undefined;
  const times = quietTimes === 1 ? "once" : quietTimes === 2 ? "twice" : `${quietTimes} times`;
  return `Looked ${times}, nothing new${cameBackAt ? `. Last ${whenWords(cameBackAt, now)}` : ""}.`;
}

/** "Stops on November 28", for one that keeps coming back until a day. */
export const followUpEnd = ({ until, status }: FollowUp, now: number): string | undefined =>
  until && status === "waiting" ? `Stops ${formatDay(until, now, "on")}` : undefined;
