import Link from "next/link";
import { useTransition } from "react";
import { MonitorDown } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { TimeAgo } from "@/components/time-ago";
import { actions, useAppUpdate } from "@/data/store";
import type { AppUpdate } from "@/data/types";
import { ReleaseNotesDialog } from "@/features/shell/release-notes-dialog";
import { AppUnreachable } from "./app-unreachable";

/**
 * The desktop app's version, with Check for updates and what came of it. An app too old to say
 * (or a copy that can't update itself) points to the downloads page instead.
 */
export function AppVersionCard({ appVersion }: { appVersion: string | null }) {
  const { available, update, failed } = useAppUpdate();
  const [checking, startChecking] = useTransition();

  if (available && !update) return failed ? <AppUnreachable /> : <Skeleton className="h-16 rounded-2xl" aria-label="Loading the app version" />;

  const check = () =>
    startChecking(async () => {
      const result = await actions.checkForUpdates();
      if (!result.ok) toast.error(result.error);
    });
  const busy = checking || update?.status === "checking";
  const canCheck = update && update.status !== "unsupported" && update.status !== "ready";

  return (
    <div className="flex flex-wrap items-center gap-3 rounded-2xl border p-4">
      <span className="grid size-9 shrink-0 place-items-center rounded-[10px] bg-muted text-muted-foreground">
        <MonitorDown className="size-4.5" aria-hidden />
      </span>
      <div className="min-w-0 flex-1 basis-48">
        <p className="font-medium tabular-nums">BotDesk {update?.currentVersion ?? appVersion ?? ""}</p>
        <p className="text-sm text-pretty text-muted-foreground" role="status">
          {update ? <Outcome update={update} /> : "This version can't update itself."}
        </p>
      </div>
      {!update || update.status === "unsupported" ? (
        <Button size="sm" variant="outline" asChild>
          <Link href="/downloads">Update the desktop app</Link>
        </Button>
      ) : update.status === "ready" ? (
        <div className="flex gap-2">
          <ReleaseNotesDialog update={update}>
            <Button size="sm" variant="ghost">What&apos;s new</Button>
          </ReleaseNotesDialog>
          <Button size="sm" onClick={() => void actions.installUpdate().then((r) => !r.ok && toast.error(r.error))}>Restart to update</Button>
        </div>
      ) : (
        canCheck && (
          <Button size="sm" variant="outline" disabled={busy || update.status === "downloading" || update.status === "available"} onClick={check}>
            {busy ? "Checking…" : "Check for updates"}
          </Button>
        )
      )}
    </div>
  );
}

function Outcome({ update }: { update: AppUpdate }) {
  const checked = update.checkedAt ? (
    <>
      {" "}Checked <TimeAgo iso={update.checkedAt} />.
    </>
  ) : null;
  switch (update.status) {
    case "checking":
      return <>Checking for a new version…</>;
    case "up-to-date":
      return <>You have the newest version.{checked}</>;
    case "available":
    case "downloading":
      return <>BotDesk {update.version} is downloading{update.percent !== null ? ` · ${update.percent}%` : ""}.</>;
    case "ready":
      return <>BotDesk {update.version} is ready. It installs when the app restarts.</>;
    case "error":
      return <>Couldn&apos;t check for updates{update.error ? `: ${update.error}` : "."}</>;
    case "unsupported":
      return <>This copy can&apos;t update itself. Get new versions from the downloads page.</>;
    default:
      return <>New versions download by themselves.{checked}</>;
  }
}
