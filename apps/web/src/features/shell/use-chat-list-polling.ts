import { useEffect } from "react";
import { actions, useAuthStatus, useIsGuest, useOrg } from "@/data/store";
import { askEvery } from "@/lib/quiet";

/** How often the chat list (unread counts, previews) is checked while the tab is in view. */
export const CHAT_LIST_POLL_MS = 20_000;

/**
 * Keeps the chat list's unread counts current. Only open chats have a live stream, so the list
 * is fetched again every 20 seconds while this tab is visible, and when you come back to it. It
 * also brings in groups you were added to and drops ones you were removed from.
 * On a server that sleeps, a page nobody uses stops asking (`lib/quiet.ts`). The org's first load
 * fetches the list already, so this doesn't on mount.
 */
export function useChatListPolling() {
  const signedIn = useAuthStatus() === "signed-in";
  const isGuest = useIsGuest();
  const orgId = useOrg().id;

  useEffect(() => {
    if (!signedIn || isGuest) return;
    const refresh = () => {
      if (document.visibilityState === "visible") void actions.refreshChats();
    };
    const stop = askEvery(CHAT_LIST_POLL_MS, refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [signedIn, isGuest, orgId]);
}
