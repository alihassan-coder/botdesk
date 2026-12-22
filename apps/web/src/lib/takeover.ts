import type { Bot, Desktop, LocalTurn, Model, ModelProvider } from "@/data/types";
import { LOCAL_PROVIDER, isLocalModel } from "./local-agents";

/*
 * Use another model (ADR 0040): what could really take over work that waits for a plan's limit or for a
 * computer, the likeliest first. A short choice, not the whole model list.
 */

export interface Takeover {
  modelId: string;
  name: string;
  /** Where it runs or who provides it: "Ali's PC", "OpenAI". */
  from: string;
  /** A local agent's id, for its logo. */
  agent?: string;
}

/** Which provider makes the models a local agent uses: the nearest thing to the one that stopped. */
const MAKER: Record<string, string> = { "claude-code": "anthropic", codex: "openai", antigravity: "gemini" };
const MOST_PROVIDER_MODELS = 4;

/**
 * `agents`: the other local agents that are ready on a computer that's on. `models`: models of connected
 * providers. First the bot's own backup, then ones the team's bots already use (they're known to
 * work here), the stopped agent's maker first; then one from each provider nobody uses yet.
 */
export function takeoverChoices({
  turn,
  bot,
  team,
  desktops,
  models,
  providers,
}: {
  turn: LocalTurn;
  bot: Bot | undefined;
  team: Bot[];
  desktops: Desktop[];
  models: Model[];
  providers: ModelProvider[];
}): { agents: Takeover[]; models: Takeover[] } {
  return { agents: readyAgents(turn, desktops), models: likelyModels(turn, bot, team, models, providers) };
}

function readyAgents(turn: LocalTurn, desktops: Desktop[]): Takeover[] {
  // Its own computer first. When that's the one that's away, it can't take over, whatever its last report said.
  const isAway = (d: Desktop) => !d.online || (d.id === turn.desktopId && turn.state !== "waiting_limit");
  const on = desktops.filter((d) => !isAway(d)).sort((a, b) => Number(b.id === turn.desktopId) - Number(a.id === turn.desktopId));
  const found = new Map<string, Takeover>();
  for (const desktop of on) {
    for (const agent of desktop.agents) {
      const model = agent.models.find((m) => m.id === "default") ?? agent.models[0];
      if (agent.id === turn.agent || agent.status !== "ready" || !model || found.has(agent.id)) continue;
      found.set(agent.id, { modelId: `${LOCAL_PROVIDER}:${agent.id}/${model.id}`, name: agent.name, from: desktop.name, agent: agent.id });
    }
  }
  return [...found.values()];
}

function likelyModels(turn: LocalTurn, bot: Bot | undefined, team: Bot[], models: Model[], providers: ModelProvider[]): Takeover[] {
  const online = models.filter((m) => !isLocalModel(m.id) && providers.find((p) => p.id === m.provider)?.status !== "invalid");
  const uses = (m: Model) => team.filter((b) => b.modelId === m.id || b.backupModelId === m.id).length;
  const isMakers = (m: Model) => m.provider === MAKER[turn.agent];
  const used = online
    .filter((m) => uses(m) > 0)
    .sort((a, b) => Number(isMakers(b)) - Number(isMakers(a)) || uses(b) - uses(a));
  const backup = online.filter((m) => m.id === bot?.backupModelId);
  const firstOfOthers = online
    .filter((m, i) => online.findIndex((o) => o.provider === m.provider) === i && !used.some((u) => u.provider === m.provider))
    .sort((a, b) => Number(isMakers(b)) - Number(isMakers(a)));
  return [...new Set([...backup, ...used, ...firstOfOthers])]
    .slice(0, MOST_PROVIDER_MODELS)
    .map((m) => ({ modelId: m.id, name: m.name, from: providers.find((p) => p.id === m.provider)?.name ?? m.provider }));
}
