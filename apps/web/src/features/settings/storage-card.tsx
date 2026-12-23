import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { flushSync } from "react-dom";
import { Cloud, Database, HardDrive } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { TimeAgo } from "@/components/time-ago";
import { actions, useAuthStatus, useCurrentUser, useFileStorage, useOrg } from "@/data/store";
import type { FileStorage } from "@/data/types";
import { formatBytes } from "@/lib/format";
import { maskedKey } from "@/lib/models";
import { describeBucket } from "@/lib/storage";
import { StorageForm } from "./storage-form";

/**
 * Settings → Computers' Storage: where the organization's files are kept now (Built in, Local, an
 * S3-compatible bucket, or Cloudinary), and (owners and admins) Change, which opens the form
 * below it. Members see the same, read-only.
 */
export function StorageCard() {
  const load = useFileStorage();
  const canManage = useCurrentUser().role !== "member";
  const authStatus = useAuthStatus();
  const orgId = useOrg().id;
  const [changing, setChanging] = useState(false);
  const changeButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (authStatus === "signed-in") void actions.loadStorage();
  }, [authStatus, orgId]);

  // Back to Change once the form closes, so keyboard focus isn't lost with it.
  const close = () => {
    flushSync(() => setChanging(false));
    changeButton.current?.focus();
  };

  if (!load.current) {
    return load.status === "error" ? (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-4 text-sm">
        Couldn&apos;t load where files are kept.
        <Button size="sm" variant="outline" onClick={() => void actions.loadStorage()}>Try again</Button>
      </div>
    ) : (
      <Skeleton className="h-24 rounded-2xl" aria-label="Loading storage" />
    );
  }

  const Icon = { local: HardDrive, database: Database, s3: Cloud, cloudinary: Cloud }[load.current.provider];
  const { provider, builtIn } = load.current;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start gap-3 rounded-2xl border p-4">
        <span className="grid size-9 shrink-0 place-items-center rounded-[10px] bg-muted text-muted-foreground">
          <Icon className="size-4.5" aria-hidden />
        </span>
        <Current storage={load.current} canManage={canManage} />
        {canManage && !changing && (
          <Button ref={changeButton} size="sm" variant="outline" onClick={() => setChanging(true)}>
            {provider === "database" ? "Use your own storage" : "Change"}
          </Button>
        )}
      </div>
      {changing && <StorageForm current={load.current} onDone={close} />}
      {provider !== "database" && builtIn && builtIn.usedBytes > 0 && (
        <p className="text-sm text-pretty text-muted-foreground">
          {size(builtIn.usedBytes)} of earlier files are still kept in BotDesk. They open as before; delete them to free that space.
        </p>
      )}
      <p className="text-sm text-muted-foreground">
        Each bot gets a folder named after it inside <Path>botdesk/</Path>, plus <Path>_shared</Path> for files every bot can read.{" "}
        <Link href="/files" className="font-medium text-brand hover:underline">Browse files</Link>
      </p>
      {!canManage && <p className="text-sm text-muted-foreground">Only owners and admins can change where files go.</p>}
    </div>
  );
}

function Current({ storage, canManage }: { storage: FileStorage; canManage: boolean }) {
  if (storage.provider === "database" && storage.builtIn) {
    const { usedBytes, quotaBytes, fileMaxBytes, serverFull } = storage.builtIn;
    return (
      <div className="min-w-0 flex-1">
        <p className="font-medium">
          Built in <span className="font-normal text-muted-foreground">· {serverFull ? `${size(usedBytes)} used, this server is full` : `${size(usedBytes)} of ${size(quotaBytes)} used`}</span>
        </p>
        <p className="text-sm text-pretty text-muted-foreground">
          {serverFull
            ? `This server's built-in storage has no room left, so nothing more can be saved here. ${canManage ? "Use your own storage to save more." : "Ask an owner or admin to connect your team's own storage."}`
            : `Nothing to set up. Files up to ${size(fileMaxBytes)} each, kept in BotDesk's database.`}
        </p>
      </div>
    );
  }
  if (storage.provider === "cloudinary" && storage.cloudinary) {
    return (
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium">Cloudinary <span className="font-normal text-muted-foreground">· {storage.cloudinary.cloudName}</span></p>
        <p className="text-xs text-muted-foreground">
          Key {maskedKey(storage.cloudinary.apiKeyHint)}
          {storage.checkedAt && <> · checked <TimeAgo iso={storage.checkedAt} /></>}
        </p>
      </div>
    );
  }
  if (storage.provider === "s3" && storage.s3) {
    return (
      <div className="min-w-0 flex-1">
        <p className="font-medium">S3-compatible</p>
        <p className="truncate font-mono text-xs text-muted-foreground" title={describeBucket(storage.s3)}>{describeBucket(storage.s3)}</p>
        <p className="text-xs text-muted-foreground">
          Key {maskedKey(storage.s3.accessKeyHint)}
          {storage.checkedAt && <> · checked <TimeAgo iso={storage.checkedAt} /></>}
        </p>
      </div>
    );
  }
  return (
    <div className="min-w-0 flex-1">
      <p className="font-medium">Local</p>
      <p className="text-sm text-pretty text-muted-foreground">On this BotDesk server.</p>
    </div>
  );
}

/** "100 MB", not "100.0 MB". */
const size = (bytes: number) => formatBytes(bytes).replace(".0 ", " ");

function Path({ children }: { children: React.ReactNode }) {
  return <code className="rounded bg-muted px-1 py-0.5 font-mono text-xs text-foreground">{children}</code>;
}
