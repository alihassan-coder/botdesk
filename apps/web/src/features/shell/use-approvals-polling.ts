import { useEffect } from "react";
import { actions, useAuthStatus, useIsGuest, useOrg, useWorkerSleeps } from "@/data/store";
import { isDesktop } from "@/lib/desktop";
import { askEvery } from "@/lib/quiet";

/** How often the waiting-approvals count is checked while the tab is in view. */
export const APPROVALS_POLL_MS = 20_000;

/**
 * Keeps the "Approvals" count in the sidebar current. There's no org-wide event stream yet,
 * so the list of waiting approvals is fetched every 20 seconds, only while this tab is
 * visible (a background tab doesn't need it), and at once when you come back to it.
 * Open chats update the count straight away from their own events. A page nobody uses stops asking
 * (`lib/quiet.ts`). The desktop app doesn't, even hidden in the tray: that's when approval
 * notifications matter most. It does on a server that sleeps itself (ADR 0061), or it would keep it awake.
 */
export function useApprovalsPolling() {
  const signedIn = useAuthStatus() === "signed-in";
  const isGuest = useIsGuest();
  const orgId = useOrg().id;
  const serverSleeps = useWorkerSleeps();

  useEffect(() => {
    if (!signedIn || isGuest) return;
    const refresh = () => {
      if (document.visibilityState === "visible" || isDesktop()) void actions.refreshPendingApprovals();
    };
    refresh();
    const stop = isDesktop() && !serverSleeps ? always(APPROVALS_POLL_MS, refresh) : askEvery(APPROVALS_POLL_MS, refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [signedIn, isGuest, orgId, serverSleeps]);
}

function always(ms: number, ask: () => void): () => void {
  const timer = setInterval(ask, ms);
  return () => clearInterval(timer);
}
