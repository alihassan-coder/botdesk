import { useEffect } from "react";
import { actions, useOrg, useRoutines } from "@/data/store";
import { askEvery } from "@/lib/quiet";

/** How often the list is checked while one of its routines is running. */
export const RUNNING_CHECK_MS = 5_000;

/** How each routine's last run went, up to date: fetched as the page opens, and again until nothing is running. */
export function useFreshRoutines() {
  const orgId = useOrg().id;
  const isRunning = useRoutines().some((r) => r.lastOutcome === "running");

  useEffect(() => void actions.refreshRoutines(), [orgId]);

  useEffect(() => {
    if (!isRunning) return;
    return askEvery(RUNNING_CHECK_MS, () => {
      if (document.visibilityState === "visible") void actions.refreshRoutines();
    });
  }, [orgId, isRunning]);
}
