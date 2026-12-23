import { useEffect, useMemo } from "react";
import { actions, useApprovals, useAuthStatus, useAway, useOrg } from "@/data/store";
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

/**
 * Loads the report, and again when you come back to the tab or the window, or something new waits for you.
 * Home is on the page before you're signed in (`AuthGate`), and stays there when you switch organization.
 */
export function useLoadAwayReport() {
  const signedIn = useAuthStatus() === "signed-in";
  const orgId = useOrg().id;
  useEffect(() => {
    if (!signedIn) return;
    const load = () => {
      if (document.visibilityState === "visible") void actions.loadAway();
    };
    load();
    document.addEventListener("visibilitychange", load);
    window.addEventListener("focus", load);
    return () => {
      document.removeEventListener("visibilitychange", load);
      window.removeEventListener("focus", load);
    };
  }, [signedIn, orgId]);

  const unlisted = useUnlistedApprovals();
  useEffect(() => {
    if (unlisted) void actions.loadAway({ force: true });
  }, [unlisted]);
}

/**
 * The approvals asked for since the report was made, as one text: it changes when a new one comes in, not
 * when you decide one here (its card stays, and says what you decided).
 */
function useUnlistedApprovals(): string {
  const { report } = useAway();
  const approvals = useApprovals();
  if (!report) return "";
  const made = Date.parse(report.until);
  return approvals.filter((a) => a.status === "pending" && Date.parse(a.requestedAt) > made && !report.approvalIds.includes(a.id)).map((a) => a.id).sort().join(" ");
}
