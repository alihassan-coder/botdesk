import { useEffect, useState } from "react";
import { useAuthStatus, useOrg, type ActionResult } from "@/data/store";

/**
 * Loads what a settings page shows once you're signed in, and again after you switch organization. Reloaded or
 * opened from a link, the page is here before the session is (`AuthGate`). Returns what went wrong, if something did.
 */
export function useLoaded(load: () => Promise<ActionResult>): string | null {
  const signedIn = useAuthStatus() === "signed-in";
  const orgId = useOrg().id;
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (!signedIn) return;
    let left = false;
    void load().then((result) => {
      if (!left) setProblem(result.ok ? null : result.error);
    });
    return () => {
      left = true;
    };
  }, [signedIn, orgId, load]);

  return problem;
}
