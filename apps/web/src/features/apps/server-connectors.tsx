import { useMemo, useState } from "react";
import { ConnectorLogo } from "@/components/connector-logo";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { actions, useAccountConnections, useServerConnectors } from "@/data/store";
import type { AccountConnection, ServerConnector } from "@/data/types";
import { splitConnectors } from "@/lib/connections";
import { AccountConnectDialog } from "./account-connect-dialog";
import { ServerConnectorCard } from "./server-connector-card";
import { YourConnections } from "./your-connections";

/**
 * API only: your connected accounts, then the server's connectors (its plugins). `part`: the ones that
 * work the moment you sign in, with what's connected and what's built in; or the rest, for More apps.
 * The screen loads them.
 */
export function ServerConnectors({ part }: { part: "works" | "more" }) {
  const connectors = useServerConnectors();
  const accounts = useAccountConnections();
  const [connecting, setConnecting] = useState<ServerConnector | null>(null);

  // Revoked accounts stay on the server for the audit log; people don't need to see them.
  const live = useMemo(() => accounts.items.filter((a) => a.status !== "revoked"), [accounts.items]);
  const byConnector = useMemo(() => {
    const map = new Map<string, AccountConnection[]>();
    for (const a of live) map.set(a.connectorId, [...(map.get(a.connectorId) ?? []), a]);
    return map;
  }, [live]);

  const split = splitConnectors(connectors.items, live);
  const cards = (items: ServerConnector[]) => (
    <div className="grid gap-3 md:grid-cols-2">
      {items.map((c) => (
        <ServerConnectorCard key={c.id} connector={c} accounts={byConnector.get(c.id) ?? []} onConnect={() => setConnecting(c)} />
      ))}
    </div>
  );
  const dialog = <AccountConnectDialog connector={connecting} onClose={() => setConnecting(null)} />;

  // The dialog stays whatever is left here: connecting an app moves its card up to the ones that work.
  if (part === "more") return <>{split.more.length > 0 && cards(split.more)}{dialog}</>;

  if (connectors.status === "loading" && connectors.items.length === 0) return <Skeleton className="h-24 rounded-2xl" />;
  if (connectors.status === "error") {
    return (
      <div className="flex items-center gap-3 rounded-2xl border border-dashed p-4 text-sm text-muted-foreground">
        <p className="flex-1">Couldn&apos;t load the apps.</p>
        <Button variant="outline" size="sm" onClick={() => void actions.loadConnections()}>Try again</Button>
      </div>
    );
  }

  return (
    <>
      {live.length > 0 && <YourConnections accounts={live} connectors={connectors.items} />}
      {split.works.length > 0 && (
        <section aria-label="Works right away">
          <h3 className="text-sm font-semibold">Works right away</h3>
          <p className="mt-1 mb-3 text-sm text-muted-foreground">Sign in with your account, then pick which bots may use it.</p>
          {cards(split.works)}
        </section>
      )}
      {split.builtIn.length > 0 && <BuiltInTools connectors={split.builtIn} />}
      {dialog}
    </>
  );
}

/** What bots have without connecting anything: a line each, since there's nothing to do here. */
function BuiltInTools({ connectors }: { connectors: ServerConnector[] }) {
  return (
    <section aria-label="Built in">
      <h3 className="mb-3 text-sm font-semibold">Built in, nothing to connect</h3>
      <ul className="flex flex-col gap-2.5 text-sm">
        {connectors.map((c) => (
          <li key={c.id} className="flex items-start gap-3">
            <ConnectorLogo connectorId={c.id} name={c.name} size="sm" decorative />
            <p className="min-w-0 text-pretty"><span className="font-medium">{c.name}</span> <span className="text-muted-foreground">{c.description}</span></p>
          </li>
        ))}
      </ul>
    </section>
  );
}
