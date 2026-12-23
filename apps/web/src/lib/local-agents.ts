import type { Desktop, LocalAgentId, Model } from "@/data/types";

/*
 * Local agents (ADR 0033): AI coding tools on a member's computer that a bot works through. A bot
 * picks one as its model, `desktop:<agent>/<model>`, from the model picker's "On your computer".
 */

/** The provider id of local agent models. It has no key and no adapter: the desktop app runs them. */
export const LOCAL_PROVIDER = "desktop";
/** What the model lists call that provider. */
export const LOCAL_GROUP_NAME = "On your computer";

const PREFIX = `${LOCAL_PROVIDER}:`;

export const LOCAL_AGENT_NAMES: Record<LocalAgentId, string> = {
  "claude-code": "Claude Code",
  codex: "Codex",
  opencode: "OpenCode",
  antigravity: "Antigravity",
  copilot: "Copilot CLI",
};

/** Each tool's own page about installing it. */
export const INSTALL_PAGES: Record<LocalAgentId, string> = {
  "claude-code": "https://code.claude.com/docs/en/quickstart",
  codex: "https://developers.openai.com/codex/cli",
  opencode: "https://opencode.ai/docs",
  antigravity: "https://antigravity.google/docs/cli",
  copilot: "https://docs.github.com/en/copilot/how-tos/set-up/install-copilot-cli",
};

/** A tool's name for people ("Claude Code"); an id this version doesn't know shows as it is. */
export const localAgentName = (id: string): string => LOCAL_AGENT_NAMES[id as LocalAgentId] ?? id;

export const isLocalModel = (modelId: string | undefined): boolean => Boolean(modelId?.startsWith(PREFIX));

/** `desktop:opencode/opencode/big-pickle` → agent `opencode`, model `opencode/big-pickle`; null for anything else. */
export function parseLocalModel(modelId: string): { agent: string; model: string } | null {
  if (!isLocalModel(modelId)) return null;
  const rest = modelId.slice(PREFIX.length);
  const slash = rest.indexOf("/");
  if (slash <= 0 || slash === rest.length - 1) return null;
  return { agent: rest.slice(0, slash), model: rest.slice(slash + 1) };
}

/** "Claude Code · sonnet": a local model the lists don't have (no desktop has it ready), by its parts. */
export function localModelLabel(modelId: string): string {
  const parsed = parseLocalModel(modelId);
  if (!parsed) return modelId;
  return `${localAgentName(parsed.agent)} · ${parsed.model === "default" ? "Default" : parsed.model}`;
}

/** Every model of every ready tool on these desktops, once each: what the API adds to your model list. */
export function localAgentModels(desktops: Desktop[]): Model[] {
  const models = new Map<string, Model>();
  for (const agent of desktops.flatMap((d) => d.agents)) {
    if (agent.status !== "ready") continue;
    for (const model of agent.models) {
      const id = `${PREFIX}${agent.id}/${model.id}`;
      if (!models.has(id)) models.set(id, { id, provider: LOCAL_PROVIDER, name: `${agent.name} · ${model.name}` });
    }
  }
  return [...models.values()];
}

/** "1:12", "10:05", "1:02:03": how long a local turn has been working. */
export function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = String(total % 60).padStart(2, "0");
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, "0")}:${seconds}` : `${minutes}:${seconds}`;
}
