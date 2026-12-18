import { useTransition } from "react";
import { Button } from "@/components/ui/button";
import { actions } from "@/data/store";

/** The desktop app didn't answer: say so, rather than loading forever, and ask it again. */
export function AppUnreachable() {
  const [retrying, startRetrying] = useTransition();
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-4 text-sm">
      Couldn&apos;t reach the desktop app.
      <Button size="sm" variant="outline" disabled={retrying} onClick={() => startRetrying(() => actions.retryDesktopApp())}>
        {retrying ? "Trying…" : "Try again"}
      </Button>
    </div>
  );
}
