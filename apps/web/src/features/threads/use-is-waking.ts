import { useEffect, useState } from "react";
import { useIsWaitingForWorker } from "@/data/store";

/** A worker that's there takes a message sooner than this, so nothing flashes by. */
const TAKEN_WITHIN_MS = 1_500;

/** The bots here can't start yet: the server sleeps while nobody needs it, and is waking up (ADR 0061). */
export function useIsWaking(threadId: string): boolean {
  const waits = useIsWaitingForWorker(threadId);
  const [long, setLong] = useState(false);

  useEffect(() => {
    if (!waits) return;
    const timer = setTimeout(() => setLong(true), TAKEN_WITHIN_MS);
    return () => {
      clearTimeout(timer);
      setLong(false);
    };
  }, [waits]);

  return waits && long;
}
