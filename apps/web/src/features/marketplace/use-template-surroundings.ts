import { useEffect, useMemo } from "react";
import {
  actions, useAccountConnections, useAuthStatus, useConnections, useConnectors, useCurrentUser, useIsDemo, useModelProblems, useModels, useModelsLoading, useOrg, useServerConnectors,
} from "@/data/store";
import { givableConnections } from "@/lib/connections";
import { isLocalModel, localAgentName, parseLocalModel } from "@/lib/local-agents";
import type { TemplateSurroundings } from "@/lib/template-needs";

/**
 * What this member's bots already have to work with: connected apps, an AI model, a coding tool on their
 * computer. Undefined while that's still loading, so a card never says "ready" or "needs" by mistake.
 */
export function useTemplateSurroundings(): TemplateSurroundings | undefined {
  const isDemo = useIsDemo();
  const { id: me, role } = useCurrentUser();
  const orgId = useOrg().id;
  const signedIn = useAuthStatus() === "signed-in";
  const accounts = useAccountConnections();
  const serverConnectors = useServerConnectors();
  const demoConnections = useConnections();
  const demoConnectors = useConnectors();
  const models = useModels();
  const modelsLoading = useModelsLoading();
  const modelProblems = useModelProblems();

  useEffect(() => {
    if (signedIn) void actions.loadConnections();
  }, [signedIn, orgId]);

  return useMemo(() => {
    if (!isDemo && (accounts.status === "loading" || serverConnectors.status === "loading" || modelsLoading)) return undefined;
    if (models.length === 0 && modelProblems.length > 0) return undefined; // the list didn't load: we don't know
    const local = models.find((m) => isLocalModel(m.id));
    const connected = isDemo
      ? demoConnections.filter((c) => c.status === "connected").map((c) => c.connectorId)
      : accounts.items.filter((a) => givableConnections([a], a.connectorId, "", { id: me, role }).length > 0).map((a) => a.connectorId);
    return {
      connectedApps: new Set(connected),
      connectableApps: new Set(isDemo ? demoConnectors.map((c) => c.id) : serverConnectors.items.filter((c) => c.setup === "ready").map((c) => c.id)),
      hasModel: models.some((m) => !isLocalModel(m.id)),
      localAgent: local && localAgentName(parseLocalModel(local.id)?.agent ?? ""),
    };
  }, [isDemo, accounts, serverConnectors, demoConnections, demoConnectors, models, modelsLoading, modelProblems, me, role]);
}
