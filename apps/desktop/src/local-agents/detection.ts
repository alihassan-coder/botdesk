/*
 * Checking every local agent at once (contract, "Detection"): all in parallel, each with a hard
 * time limit on top of the adapters' own, so one stuck tool can't hold up the others.
 */
import { agentResult, type AgentAdapter, type AgentEnv } from "./agents/adapter";
import { AGENT_IDS, type AgentId, type DetectedAgent } from "./types";

/** Longer than any adapter's own limits added up (10 s + 15 s + 30 s + 5 s), so this is only a backstop. */
export const DETECT_ALL_LIMIT_MS = 75_000;

export async function detectAgents(adapters: Map<AgentId, AgentAdapter>, env: AgentEnv, limitMs = DETECT_ALL_LIMIT_MS): Promise<DetectedAgent[]> {
  const checks = AGENT_IDS.filter((id) => adapters.has(id)).map((id) => {
    const adapter = adapters.get(id) as AgentAdapter;
    const failed = (detail: string) => agentResult({ id, name: adapter.name, signInCommand: null }, { status: "error", detail });
    let timer: NodeJS.Timeout | undefined;
    const limit = new Promise<DetectedAgent>((resolve) => {
      timer = setTimeout(() => resolve(failed("The check took too long.")), limitMs);
    });
    const check = adapter.detect(env).catch((error: unknown) => failed(`The check failed: ${error instanceof Error ? error.message : String(error)}`));
    return Promise.race([check, limit]).finally(() => clearTimeout(timer));
  });
  return Promise.all(checks);
}

/**
 * A new check, with one allowance: a ready agent whose re-check fails (a slow machine, a timeout) stays
 * ready once, so turns don't fail for a hiccup; a second failure in a row counts. `excused` holds the
 * agents on their allowance now.
 */
export function settleChecks(previous: readonly DetectedAgent[], next: readonly DetectedAgent[], excused: ReadonlySet<AgentId>): { agents: DetectedAgent[]; excused: Set<AgentId> } {
  const stillExcused = new Set<AgentId>();
  const agents = next.map((agent) => {
    const before = previous.find((a) => a.id === agent.id);
    if (agent.status !== "error" || before?.status !== "ready" || excused.has(agent.id)) return agent;
    stillExcused.add(agent.id);
    return before;
  });
  return { agents, excused: stillExcused };
}
