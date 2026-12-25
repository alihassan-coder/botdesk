"use client";

import { useEffect, useState } from "react";
import { ConnectorLogo } from "@/components/connector-logo";
import { Button } from "@/components/ui/button";
import { actions, useAuthStatus, useConnections, useConnectors, useIsDemo, useMcpServers, useOrg } from "@/data/store";
import type { Connector } from "@/data/types";
import { PageHeader } from "@/features/shell/page-header";
import { ConnectDialog } from "./connect-dialog";
import { McpServers } from "./mcp-servers";
import { MoreApps } from "./more-apps";
import { OwnApis } from "./own-apis";
import { ServerConnectors } from "./server-connectors";
import { ToolList } from "./tool-list";

/**
 * /apps — what your bots can reach: what's connected, then the apps that work the moment you sign in, then
 * what every bot has already. Everything that takes more setting up, or that we haven't proven, is behind
 * "More apps". The demo connects its mock apps.
 */
export function AppsScreen() {
  const isDemo = useIsDemo();
  const connectors = useConnectors();
  const [connecting, setConnecting] = useState<Connector | null>(null);

  const signedIn = useAuthStatus() === "signed-in";
  const orgId = useOrg().id;
  const mcpServers = useMcpServers();
  const available = connectors.filter((c) => c.available && c.category !== "mcp");
  const customMcp = connectors.filter((c) => c.available && c.category === "mcp");

  useEffect(() => {
    if (!signedIn) return;
    void actions.loadConnections();
    void actions.loadMcpServers();
    void actions.loadOwnApis();
  }, [signedIn, orgId]);

  return (
    <div className="flex h-full flex-col">
      <PageHeader title="Connect apps" />
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-4xl flex-col gap-10 p-4 md:p-8">
          <div>
            <h2 className="text-2xl font-semibold tracking-tight">Connect apps</h2>
            <p className="mt-1 text-sm text-muted-foreground">Let your bots work in the apps you use. What each one may do without asking is its security level, which you set.</p>
          </div>

          {isDemo ? (
            <>
              <Connections connectors={connectors} />
              <section aria-label="Works right away">
                <h3 className="mb-3 text-sm font-semibold">Works right away</h3>
                <div className="grid gap-3 md:grid-cols-2">
                  {available.map((c) => <ConnectorCard key={c.id} connector={c} onConnect={() => setConnecting(c)} />)}
                </div>
              </section>
            </>
          ) : (
            <ServerConnectors part="works" />
          )}

          {(mcpServers.items.length > 0 || mcpServers.status === "error") && <McpServers />}

          <OwnApis />

          <MoreApps>
            {customMcp.map((c) => <ConnectorCard key={c.id} connector={c} onConnect={() => setConnecting(c)} />)}
          </MoreApps>
        </div>
      </div>
      {isDemo && <ConnectDialog connector={connecting} onClose={() => setConnecting(null)} />}
    </div>
  );
}

/** MOCK: the demo's connected accounts. */
function Connections({ connectors }: { connectors: Connector[] }) {
  const connections = useConnections();
  return (
    <section aria-label="Connected">
      <h3 className="mb-3 text-sm font-semibold">Connected</h3>
      {connections.length === 0 && <p className="text-sm text-muted-foreground">Nothing connected yet.</p>}
      <ul className="flex flex-col gap-2">
        {connections.map((conn) => {
          const connector = connectors.find((c) => c.id === conn.connectorId);
          if (!connector) return null;
          return (
            <li key={conn.id} className="flex items-center gap-3 rounded-2xl border bg-card p-4">
              <ConnectorLogo connectorId={connector.id} name={connector.name} decorative />
              <div className="min-w-0 flex-1">
                <p className="font-medium">{connector.name}</p>
                <p className="truncate text-sm text-muted-foreground">{conn.account}</p>
              </div>
              <span className="hidden rounded-full bg-success/12 px-2 py-0.5 text-xs font-medium text-success sm:inline">Connected</span>
              <Button variant="ghost" size="sm" onClick={() => actions.disconnectApp(conn.id)}>Disconnect</Button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function ConnectorCard({ connector: c, onConnect }: { connector: Connector; onConnect: () => void }) {
  return (
    <article className="flex flex-col gap-3 rounded-2xl border bg-card p-4">
      <div className="flex items-center gap-3">
        <ConnectorLogo connectorId={c.id} name={c.name} decorative />
        <div className="min-w-0 flex-1">
          <p className="font-medium">{c.name}</p>
          <p className="text-xs text-muted-foreground">by {c.publisher}</p>
        </div>
        <Button size="sm" onClick={onConnect} aria-label={`Connect ${c.name}`}>Connect</Button>
      </div>
      <p className="text-sm text-muted-foreground">{c.description}</p>
      {c.tools.length > 0 && <ToolList tools={c.tools.map((t) => ({ name: t.name, label: t.description, risk: t.risk }))} />}
    </article>
  );
}
