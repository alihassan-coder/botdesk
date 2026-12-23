/**
 * Small, pure formatting helpers. No React, no dates read from the clock:
 * callers pass `now` in, so these are easy to test and give the same result
 * on the server and in the browser.
 */

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** Short "how long ago" label for lists: "now", "5m", "3h", "Yesterday", "Mon", "Nov 4". */
export function formatShortAgo(iso: string, now: number): string {
  const then = new Date(iso).getTime();
  const diff = Math.max(0, now - then);

  if (diff < MINUTE) return "now";
  if (diff < HOUR) return `${Math.floor(diff / MINUTE)}m`;
  if (diff < DAY) return `${Math.floor(diff / HOUR)}h`;
  if (diff < 2 * DAY) return "Yesterday";
  if (diff < 7 * DAY) return new Date(then).toLocaleDateString("en-US", { weekday: "short" });
  return new Date(then).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

/** Which day, inside a sentence: "today", "yesterday", "Nov 28" (with `on`: "on Nov 28"). */
export function formatDay(iso: string, now: number, on = ""): string {
  const day = new Date(iso);
  if (day.toDateString() === new Date(now).toDateString()) return "today";
  if (day.toDateString() === new Date(now - DAY).toDateString()) return "yesterday";
  return `${on && `${on} `}${day.toLocaleDateString("en-US", { month: "short", day: "numeric" })}`;
}

/** Clock time for a message, e.g. "9:41 AM", where you are (or in `timeZone`). */
export function formatClockTime(iso: string, timeZone?: string): string {
  return new Date(iso).toLocaleTimeString("en-US", { timeZone, hour: "numeric", minute: "2-digit" });
}

/** A moment on another place's clock, e.g. a routine's next run in its time zone: "Mon, Nov 16, 9:00 AM". */
export function formatInZone(iso: string, timeZone: string): string {
  return new Date(iso).toLocaleString("en-US", { timeZone, weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

/** Human file size: "980 B", "18 KB", "1.4 MB". */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Money in US dollars: "$31.40". */
export function formatUsd(amount: number): string {
  return amount.toLocaleString("en-US", { style: "currency", currency: "USD" });
}

/** Compact counts: 980 → "980", 12_400 → "12.4k", 2_000_000 → "2M". */
export function formatCount(n: number): string {
  return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(n).toLowerCase().replace("m", "M");
}

/** A count with its noun: 1 → "1 bot", 3 → "3 bots", and irregular ones like "1 person", "2 people". */
export function pluralize(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** The letter shown in a letter avatar: first letter of the first word. */
export function initialOf(name: string): string {
  return name.trim().charAt(0).toUpperCase() || "?";
}
