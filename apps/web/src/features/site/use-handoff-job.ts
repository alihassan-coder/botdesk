import { useEffect, useState } from "react";
import { JOBS, type HandoffJob } from "./handoff-jobs";

/** How long the old job takes to fade out before the new one comes in (an exit: short). */
export const LEAVE_MS = 150;

/*
 * Which job the hand-off scene plays. Choosing one doesn't swap the scene at once: for
 * LEAVE_MS the teammates and the message that change fade out (`leaving`), then the new job
 * is `shown` and fades in. With reduced motion it swaps straight away.
 */
export function useHandoffJob(reduced: boolean) {
  const [chosen, setChosen] = useState<HandoffJob>(JOBS[0]);
  const [shown, setShown] = useState<HandoffJob>(JOBS[0]);
  /** True once the visitor has picked a job, so the first paint never animates in. */
  const [swapped, setSwapped] = useState(false);

  useEffect(() => {
    if (chosen === shown) return;
    const timer = window.setTimeout(() => setShown(chosen), LEAVE_MS);
    return () => clearTimeout(timer);
  }, [chosen, shown]);

  function choose(id: string) {
    const job = JOBS.find((j) => j.id === id);
    if (!job) return;
    setChosen(job);
    setSwapped(true);
    if (reduced) setShown(job);
  }

  return { chosen, shown, leaving: chosen !== shown, swapped, choose };
}
