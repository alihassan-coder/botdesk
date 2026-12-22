import { useEffect, useState } from "react";

/** Longer than it takes to notice that something moved, and stop a tap that was already on its way. */
export const SETTLE_MS = 700;

/**
 * True for a moment after something appears (`shown`), not when it was there from the start. It has just
 * pushed everything below it down: kept out of reach that long, a tap that was meant for a chat can't land
 * on Approve.
 */
export function useSettling(shown: boolean): boolean {
  const [settled, setSettled] = useState(shown);
  if (!shown && settled) setSettled(false);
  useEffect(() => {
    if (!shown || settled) return;
    const timer = setTimeout(() => setSettled(true), SETTLE_MS);
    return () => clearTimeout(timer);
  }, [shown, settled]);
  return shown && !settled;
}
