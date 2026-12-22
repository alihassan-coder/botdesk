import { useEffect, useMemo } from "react";
import { actions, useApprovals, useAway } from "@/data/store";
import { awayCounts, awaySize } from "@/lib/away";

/** The away report as it stands: its numbers go down as you decide what needs you. */
export function useAwayReport() {
  const away = useAway();
  const approvals = useApprovals();
  return useMemo(() => {
    if (!away.report) return { status: away.status, report: null };
    const counts = awayCounts(away.report, approvals);
    return { status: away.status, report: away.report, counts, size: awaySize(counts) };
  }, [away, approvals]);
}

/** Loads the report, and again when you come back to the tab. */
export function useLoadAwayReport() {
  useEffect(() => {
    const load = () => {
      if (document.visibilityState === "visible") void actions.loadAway();
    };
    load();
    document.addEventListener("visibilitychange", load);
    return () => document.removeEventListener("visibilitychange", load);
  }, []);
}
