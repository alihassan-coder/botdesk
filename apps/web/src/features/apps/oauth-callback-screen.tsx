"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { CircleCheck, CircleX, ListChecks } from "lucide-react";
import { toast } from "sonner";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { actions, useAccountConnections, useAllBotTools, useAuthStatus, useBots, useBotsLoading, useCurrentUser, useIsDemo, useMcpServers, useServerConnectors } from "@/data/store";
import type { AccountConnection } from "@/data/types";
import { PageHeader } from "@/features/shell/page-header";
import { CONNECT_APPS, botsForAccount, callbackOutcome, newestAccount, readOAuthReturn, returnLabel } from "@/lib/connections";
import { waitingLabel } from "@/lib/mcp-review";
import { BotAccess } from "./bot-access";

/** How long "Connected" shows before the page goes back by itself. */
export const RETURN_AFTER_MS = 2000;

const noSubscription = () => () => {};

/**
 * Where the browser lands after signing in with an app's provider. The API has already saved
 * (or refused) the connection; this page says how it went and leads back to where Connect was
 * pressed (`actions.startOAuth` remembered it; Connect apps if not). A new account asks right here
 * which bots may use it. One your bots use already (you signed in again) goes back by itself after a
 * moment, and so does Connect in the marketplace: hiring gives the bot the account. A failure stays, so
 * its reason can be read. After an MCP server's sign-in it stays too: Review tools comes first.
 */
export function OAuthCallbackScreen({ result, code, connector }: { result: string | null; code: string | null; connector: string | null }) {
  const outcome = callbackOutcome(result, code, connector);
  const mcp = outcome.ok && outcome.connectorId?.startsWith("mcp-") ? outcome.connectorId : null;
  const router = useRouter();
  // Only the browser knows the remembered page: the server's HTML (and hydration) say Connect apps.
  const remembered = useSyncExternalStore(noSubscription, readOAuthReturn, () => CONNECT_APPS);
  const back = mcp ? CONNECT_APPS : remembered;
  const access = useNewAccount(outcome.ok && !mcp && !back.startsWith("/marketplace") ? outcome.connectorId : null);
  const goesBack = outcome.ok && !mcp && access.status === "nothing-to-ask";

  useEffect(() => {
    if (outcome.ok) toast.success("Connected", { id: "oauth-connected" }); // an id, so a second effect run shows one toast
  }, [outcome.ok]);

  useEffect(() => {
    if (!goesBack) return;
    const timer = setTimeout(() => router.replace(back), RETURN_AFTER_MS);
    return () => clearTimeout(timer);
  }, [goesBack, back, router]);

  return (
    <div className="flex h-full flex-col">
      <PageHeader title="Connect apps" />
      <div className="mx-auto flex w-full max-w-xl flex-col gap-4 p-4 md:p-8">
        {mcp ? (
          <McpSignedIn pluginId={mcp} />
        ) : outcome.ok ? (
          <Alert>
            <CircleCheck />
            <AlertTitle>{access.status === "ask" ? `${access.appName} is connected` : "Connected"}</AlertTitle>
            <AlertDescription>
              {access.status === "ask" ? access.account.accountLabel : goesBack ? `Taking you back to ${returnLabel(back)}…` : "Looking up your bots…"}
            </AlertDescription>
          </Alert>
        ) : (
          <Alert variant="destructive">
            <CircleX />
            <AlertTitle>Not connected</AlertTitle>
            <AlertDescription>{outcome.message}</AlertDescription>
          </Alert>
        )}
        {access.status === "loading" && <Skeleton className="h-40 rounded-2xl" />}
        {access.status === "ask" ? (
          <BotAccess account={access.account} appName={access.appName} onDone={() => router.replace(back)} />
        ) : (
          <Button asChild className="self-start" variant={mcp ? "outline" : "default"}>
            <Link href={back}>Back to {returnLabel(back)}</Link>
          </Button>
        )}
      </div>
    </div>
  );
}

type NewAccount = { status: "loading" | "nothing-to-ask" } | { status: "ask"; account: AccountConnection; appName: string };

/**
 * The account that was just connected, if no bot may use it yet, once the bots' Tools are known. It's
 * "loading" while the session is restored too: this page is the first thing the app opens after a sign-in.
 */
function useNewAccount(connectorId: string | null): NewAccount {
  const isDemo = useIsDemo();
  const signedIn = useAuthStatus() === "signed-in";
  const me = useCurrentUser().id;
  const bots = useBots();
  const botsLoading = useBotsLoading();
  const accounts = useAccountConnections();
  const connectors = useServerConnectors().items;
  const tools = useAllBotTools();
  const [loadedFor, setLoadedFor] = useState<string | null>(null);

  useEffect(() => {
    if (!connectorId || !signedIn || botsLoading) return;
    let current = true;
    void Promise.all([actions.loadConnections(), actions.loadToolsOfBots()]).then(() => current && setLoadedFor(connectorId));
    return () => {
      current = false;
    };
  }, [connectorId, signedIn, botsLoading]);

  // Decided once, when it's all loaded: giving a bot the account must not make the question vanish.
  const [asked, setAsked] = useState<NewAccount | null>(null);
  if (asked) return asked;
  if (!connectorId || isDemo) return { status: "nothing-to-ask" };
  if (loadedFor !== connectorId) return { status: "loading" };
  const account = newestAccount(accounts.items, connectorId, me);
  const rows = account ? botsForAccount(account, bots, tools) : [];
  const answer: NewAccount = account && rows.length > 0 && !rows.some((r) => r.has)
    ? { status: "ask", account, appName: connectors.find((c) => c.id === connectorId)?.name ?? "it" }
    : { status: "nothing-to-ask" };
  setAsked(answer);
  return answer;
}

/** An MCP server's sign-in worked: its tools are listed now, and wait for the review (ADR 0012 §4). */
function McpSignedIn({ pluginId }: { pluginId: string }) {
  const signedIn = useAuthStatus() === "signed-in";
  const server = useMcpServers().items.find((s) => s.pluginId === pluginId);
  const waiting = server ? waitingLabel(server.tools) : null;

  useEffect(() => {
    if (signedIn) void actions.loadMcpServers();
  }, [signedIn]);

  return (
    <>
      <Alert>
        <CircleCheck />
        <AlertTitle>Signed in{server ? ` to ${server.name}` : ""}</AlertTitle>
        <AlertDescription>
          {waiting ? `${waiting}. ` : ""}No bot gets this MCP server&apos;s tools until an owner or admin has reviewed them, and it&apos;s on in the bot&apos;s Tools.
        </AlertDescription>
      </Alert>
      {server && (
        <Button asChild className="self-start">
          <Link href={`/apps/mcp/${server.id}`}><ListChecks /> Review tools</Link>
        </Button>
      )}
    </>
  );
}
