import { useEffect } from "react";
import { actions, useAuthStatus, useIsGuest, useOrg } from "@/data/store";
import { isDesktop } from "@/lib/desktop";
import { askEvery } from "@/lib/quiet";

/** How often the waiting-approvals count is checked while the tab is in view. */
export const APPROVALS_POLL_MS = 20_000;

/**
 * Keeps the "Approvals" count in the sidebar current. There's no org-wide event stream yet,
 * so the list of waiting approvals is fetched every 20 seconds, only while this tab is
 * visible (a background tab doesn't need it), and at once when you come back to it.
 * Open chats update the count straight away from their own events. In the desktop app it keeps
 * polling while the window is hidden in the tray: that's when approval notifications matter most.
 * On a server that sleeps, a page nobody uses stops asking (`lib/quiet.ts`), the desktop app's too.
 */
export function useApprovalsPolling() {
  const signedIn = useAuthStatus() === "signed-in";
  const isGuest = useIsGuest();
  const orgId = useOrg().id;

  useEffect(() => {
    if (!signedIn || isGuest) return;
    const refresh = () => {
      if (document.visibilityState === "visible" || isDesktop()) void actions.refreshPendingApprovals();
    };
    refresh();
    const stop = askEvery(APPROVALS_POLL_MS, refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [signedIn, isGuest, orgId]);
}
