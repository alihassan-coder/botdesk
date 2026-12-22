import { useEffect, useState } from "react";

/** Longer than it takes to notice that something moved, and stop a tap that was already on its way. */
export const SETTLE_MS = 700;

/**
 * True while `loading`, and for a moment after. What appears then has just pushed everything below it down:
 * kept out of reach that long, a tap that was meant for a chat can't land on Approve.
 */
export function useSettling(loading: boolean): boolean {
  const [settling, setSettling] = useState(loading);
  if (loading && !settling) setSettling(true);
  useEffect(() => {
    if (loading || !settling) return;
    const timer = setTimeout(() => setSettling(false), SETTLE_MS);
    return () => clearTimeout(timer);
  }, [loading, settling]);
  return settling;
}
