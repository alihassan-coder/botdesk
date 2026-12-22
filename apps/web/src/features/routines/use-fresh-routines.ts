import { useEffect } from "react";
import { actions, useOrg, useRoutines } from "@/data/store";

/** How often the list is checked while one of its routines is running. */
export const RUNNING_CHECK_MS = 5_000;

/** How each routine's last run went, up to date: fetched as the page opens, and again until nothing is running. */
export function useFreshRoutines() {
  const orgId = useOrg().id;
  const isRunning = useRoutines().some((r) => r.lastOutcome === "running");

  useEffect(() => void actions.refreshRoutines(), [orgId]);

  useEffect(() => {
    if (!isRunning) return;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void actions.refreshRoutines();
    }, RUNNING_CHECK_MS);
    return () => clearInterval(timer);
  }, [orgId, isRunning]);
}
