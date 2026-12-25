import { useState } from "react";
import { Pencil, Plus, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { ConnectorLogo } from "@/components/connector-logo";
import { actions, useCurrentUser, useOwnApis } from "@/data/store";
import type { OwnApi } from "@/data/types";
import { docsLine } from "@/lib/own-api";
import { OwnApiDialog } from "./own-api-dialog";

/**
 * Connect apps: any app with an API (ADR 0060). Everyone sees which are connected; owners and admins connect,
 * edit, refresh and remove them. Hidden for a member while there is nothing to see.
 */
export function OwnApis() {
  const { status, items } = useOwnApis();
  const isAdmin = useCurrentUser().role !== "member";
  const [editing, setEditing] = useState<OwnApi | "new" | null>(null);
  if (!isAdmin && items.length === 0) return null;

  return (
    <section aria-label="Any other app">
      <h3 className="mb-3 text-sm font-semibold">Any other app</h3>
      <ul className="flex flex-col gap-2">
        {items.map((api) => <OwnApiRow key={api.id} api={api} canManage={isAdmin} onEdit={() => setEditing(api)} />)}
        {status === "error" && (
          <li className="flex items-center gap-3 rounded-2xl border border-dashed p-4 text-sm text-muted-foreground">
            <p className="flex-1">Couldn&apos;t load the apps connected by their API.</p>
            <Button variant="outline" size="sm" onClick={() => void actions.loadOwnApis()}>Try again</Button>
          </li>
        )}
        {isAdmin && (
          <li className="flex flex-wrap items-center gap-3 rounded-2xl border border-dashed p-4">
            <ConnectorLogo connectorId="api" name="Any API" decorative />
            <div className="min-w-48 flex-1">
              <p className="font-medium">Connect any API</p>
              <p className="text-sm text-pretty text-muted-foreground">Your shop, your booking system, your own software. If it has an API and a key, a bot can work in it.</p>
            </div>
            <Button size="sm" variant={items.length > 0 ? "outline" : "default"} onClick={() => setEditing("new")}><Plus /> Connect</Button>
          </li>
        )}
      </ul>
      <OwnApiDialog open={editing !== null} api={editing === "new" ? null : editing} onClose={() => setEditing(null)} />
    </section>
  );
}

function OwnApiRow({ api, canManage, onEdit }: { api: OwnApi; canManage: boolean; onEdit: () => void }) {
  const [refreshing, setRefreshing] = useState(false);

  async function refresh() {
    setRefreshing(true);
    const result = await actions.refreshOwnApi(api.id);
    setRefreshing(false);
    if (!result.ok) return void toast.error(result.error);
    toast.success(`Read ${api.name}'s documentation again`);
  }

  return (
    <li className="flex flex-col gap-3 rounded-2xl border bg-card p-4" aria-label={api.name}>
      <div className="flex items-center gap-3">
        <ConnectorLogo connectorId={api.pluginId} name={api.name} decorative />
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">{api.name}</p>
          <p className="truncate text-sm text-muted-foreground">{api.address.replace(/^https?:\/\//, "")}</p>
        </div>
      </div>
      <p className="text-sm text-pretty text-muted-foreground">{docsLine(api)}.</p>
      {api.docsProblem && <p role="status" className="text-sm text-pretty text-destructive">Couldn&apos;t read its documentation. {api.docsProblem}</p>}
      {canManage && (
        <div className="flex flex-wrap items-center gap-1">
          <Button size="sm" variant="ghost" onClick={onEdit} aria-label={`Edit ${api.name}`}><Pencil /> Edit</Button>
          <Button size="sm" variant="ghost" onClick={() => void refresh()} disabled={refreshing} aria-label={`Refresh ${api.name}`}>
            <RefreshCw className={refreshing ? "animate-spin motion-reduce:animate-none" : undefined} /> Refresh
          </Button>
          <RemoveButton api={api} />
        </div>
      )}
    </li>
  );
}

function RemoveButton({ api }: { api: OwnApi }) {
  const remove = async () => {
    const result = await actions.removeOwnApi(api.id);
    if (!result.ok) return void toast.error(result.error);
    toast.success(`Removed ${api.name}`);
  };
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button variant="ghost" size="sm" aria-label={`Remove ${api.name}`}>Remove</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Remove {api.name}?</AlertDialogTitle>
          <AlertDialogDescription>Every bot loses it straight away, and BotDesk forgets its key. Nothing changes in {api.name} itself. You can connect it again later.</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep it</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={remove}>Remove</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
