import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import { actions, useAuthStatus, useDatabaseAway } from "@/data/store";
import { isDesktop } from "@/lib/desktop";
import { isInstalled } from "@/lib/push";
import { DATABASE_AWAY, SAVED_IS_SAFE } from "./database-notice";
import { BotdeskMark } from "./logo";
import { useApprovalsPolling } from "./use-approvals-polling";
import { useChatListPolling } from "./use-chat-list-polling";

/**
 * Shows the app only to signed-in people. On first load it checks for a saved session;
 * if there isn't one, it sends you to sign in and brings you back here afterwards. A visitor
 * who opens the app's home (/home) signed out gets the landing page (/) instead; in the desktop
 * app and from a phone's home screen, which open /home, they get sign-in (an app has no use for the landing page).
 * Signing out (from the user menu) goes to a plain sign-in page, since you chose to leave.
 * While the server's database doesn't answer, nobody can tell whether you're signed in: it says so and
 * goes on by itself, instead of asking you to sign in for nothing.
 *
 * The page is always rendered, just hidden and inert until you're signed in. Next.js
 * prerenders every route segment under this gate (Cache Components checks that each
 * one renders, for instant navigation), and the session is only known in the browser,
 * so leaving `children` out would drop every page from the prerender.
 */
export function AuthGate({ children }: { children: React.ReactNode }) {
  const status = useAuthStatus();
  const router = useRouter();
  const databaseAway = useDatabaseAway();
  const wasSignedIn = useRef(false);
  const signedIn = status === "signed-in";
  useApprovalsPolling();
  useChatListPolling();

  useEffect(() => {
    if (status === "unknown") actions.restoreSession();
    if (status === "signed-in") wasSignedIn.current = true;
    if (status === "signed-out") router.replace(wasSignedIn.current ? "/sign-in" : signInAndComeBack());
  }, [status, router]);

  return (
    <>
      {!signedIn && databaseAway && (
        <div role="status" className="flex h-svh flex-col items-center justify-center gap-3 px-6 text-center">
          <BotdeskMark className="size-9 text-muted-foreground/50" />
          <p className="font-medium">{DATABASE_AWAY}</p>
          <p className="max-w-sm text-sm text-balance text-muted-foreground">{SAVED_IS_SAFE}</p>
        </div>
      )}
      {!signedIn && !databaseAway && (
        <div className="grid h-svh place-items-center" aria-busy="true" aria-label="Loading botdesk">
          <BotdeskMark className="size-9 motion-safe:animate-pulse text-muted-foreground/50" />
        </div>
      )}
      <div hidden={!signedIn} inert={!signedIn} className="contents">
        {children}
      </div>
    </>
  );
}

function signInAndComeBack() {
  if (window.location.pathname === "/home" && !isDesktop() && !isInstalled()) return "/";
  const here = window.location.pathname + window.location.search;
  return `/sign-in?next=${encodeURIComponent(here)}`;
}
