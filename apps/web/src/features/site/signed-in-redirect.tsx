"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { actions, useAuthStatus, useIsGuest } from "@/data/store";

/**
 * On the landing page: someone already signed in on this device goes straight to the app's home.
 * A guest exploring the demo stays, so the page can still be read (and Try the demo opens it again).
 * The session is only known in the browser, so this asks for it on every visit; until it answers,
 * the landing page shows as it does to anyone.
 */
export function SignedInRedirect() {
  const status = useAuthStatus();
  const guest = useIsGuest();
  const router = useRouter();

  useEffect(() => {
    if (status === "unknown") actions.restoreSession();
    if (status === "signed-in" && !guest) router.replace("/home");
  }, [status, guest, router]);

  return null;
}
