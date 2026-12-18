import { useState, useTransition } from "react";
import { ArrowDownToLine, Sparkles, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { actions, useAppUpdate } from "@/data/store";
import { ReleaseNotesDialog } from "./release-notes-dialog";

const DISMISSED = "botdesk:update-notice-hidden";

/** What was hidden this session: the version and the step, so hiding the download doesn't hide "ready". */
function readHidden(): string | null {
  try {
    return window.sessionStorage.getItem(DISMISSED);
  } catch {
    return null;
  }
}

/**
 * The desktop app's own update, on top of the app: "BotDesk 0.3.0 is downloading · 42%", then
 * "BotDesk 0.3.0 is ready" with Restart to update and What's new. Hidden for the session when you
 * close it; it comes back on the next launch while the update still waits. Never in a browser.
 */
export function UpdateBanner() {
  const { update } = useAppUpdate();
  const [hidden, setHidden] = useState(readHidden);
  const [restarting, startRestarting] = useTransition();

  const ready = update?.status === "ready";
  const downloading = update?.status === "available" || update?.status === "downloading";
  if (!update?.version || !(ready || downloading)) return null;
  const key = `${update.version}:${ready ? "ready" : "downloading"}`;
  if (hidden === key) return null;

  const hide = () => {
    try {
      window.sessionStorage.setItem(DISMISSED, key);
    } catch {}
    setHidden(key);
  };
  const restart = () =>
    startRestarting(async () => {
      const result = await actions.installUpdate();
      if (!result.ok) toast.error(result.error);
    });

  return (
    <div
      role="status"
      className="relative flex flex-wrap items-center gap-x-3 gap-y-2 border-b bg-brand/5 px-4 py-2 text-sm motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-top-1 motion-safe:duration-200"
    >
      {ready ? <Sparkles className="size-4 shrink-0 text-brand" aria-hidden /> : <ArrowDownToLine className="size-4 shrink-0 text-brand" aria-hidden />}
      <p className="min-w-0 flex-1 basis-48 font-medium">
        {ready ? (
          `BotDesk ${update.version} is ready`
        ) : (
          <>
            BotDesk {update.version} is downloading
            {update.percent !== null && <span className="font-normal text-muted-foreground tabular-nums"> · {update.percent}%</span>}
          </>
        )}
      </p>
      {ready && (
        <div className="flex items-center gap-2">
          <ReleaseNotesDialog update={update}>
            <Button size="sm" variant="ghost">What&apos;s new</Button>
          </ReleaseNotesDialog>
          <Button size="sm" disabled={restarting} onClick={restart}>{restarting ? "Restarting…" : "Restart to update"}</Button>
        </div>
      )}
      <Button size="icon-sm" variant="ghost" className="tap-target -mr-1 shrink-0" aria-label="Hide until next time" title="Hide until next time" onClick={hide}>
        <X />
      </Button>
      {downloading && (
        <div
          role="progressbar"
          aria-label={`Downloading BotDesk ${update.version}`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={update.percent ?? undefined}
          className="absolute inset-x-0 bottom-0 h-0.5 overflow-hidden bg-brand/10"
        >
          <div
            className="h-full origin-left bg-brand transition-transform duration-500 ease-out motion-reduce:transition-none"
            style={{ transform: `scaleX(${(update.percent ?? 0) / 100})` }}
          />
        </div>
      )}
    </div>
  );
}
