"use client";

import { useNow } from "@/hooks/use-now";
import { formatClockTime, formatDay, formatShortAgo } from "@/lib/format";

/*
 * Times depend on the viewer's clock and timezone, which the server doesn't know.
 * These components render nothing on the server and fill in right after the page
 * loads (see useNow), so server and browser HTML always match.
 */

/** "5m", "3h", "Yesterday"… */
export function TimeAgo({ iso, className }: { iso: string; className?: string }) {
  const now = useNow();
  return (
    <time dateTime={iso} className={className}>
      {now === null ? "" : formatShortAgo(iso, now)}
    </time>
  );
}

/** "9:41 AM", in the viewer's timezone. */
export function ClockTime({ iso, className }: { iso: string; className?: string }) {
  const now = useNow();
  return (
    <time dateTime={iso} className={className}>
      {now === null ? "" : formatClockTime(iso)}
    </time>
  );
}

/** "today", "yesterday", "Nov 28" (with `prefix`: "on Nov 28"), for the middle of a sentence. */
export function Day({ iso, prefix }: { iso: string; prefix?: "on" }) {
  const now = useNow();
  return <time dateTime={iso}>{now === null ? "" : formatDay(iso, now, prefix)}</time>;
}
