import Link from "next/link";
import { useAccountConnections, useModelProviders } from "@/data/store";

const BRAVE = "brave-search";

/**
 * Settings → Models & keys: that bots can't search the web with the keys there are, and what fixes it (ADR 0038).
 * Without this, a bot on Gemini or Groq alone answers from memory and nobody knows why. Nothing while they can,
 * or while we don't know yet.
 */
export function WebSearchNote({ canManage }: { canManage: boolean }) {
  const providers = useModelProviders();
  const accounts = useAccountConnections();

  const connected = providers.filter((p) => p.connected);
  const searchers = providers.filter((p) => p.searchesWeb);
  const brave = accounts.items.some((a) => a.connectorId === BRAVE && a.status === "active");
  // `searchers` is empty when an older API doesn't say.
  if (connected.length === 0 || searchers.length === 0 || accounts.status !== "ready") return null;
  if (brave || connected.some((p) => p.searchesWeb)) return null;

  const names = new Intl.ListFormat("en", { type: "disjunction" }).format(searchers.map((p) => p.name));
  return (
    <p className="mb-3 rounded-2xl border border-dashed p-4 text-sm text-pretty text-muted-foreground">
      <span className="font-medium text-foreground">Bots can&apos;t search the web with these keys.</span>{" "}
      {canManage ? (
        <><Link href="/apps" className="font-medium text-foreground underline underline-offset-4">Connect Brave Search</Link>, or add a key for {names}.</>
      ) : (
        <>An owner or admin can connect Brave Search, or add a key for {names}.</>
      )}
    </p>
  );
}
