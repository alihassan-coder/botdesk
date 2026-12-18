/*
 * The five local agents (contract, "Ids and names"): which program each is, how to sign in, and
 * which adapter drives it. Programs and argument lists are fixed here and nowhere else.
 */
import type { AgentId } from "../types";
import { createAcpAdapter } from "./acp";
import { DETECT_TIMEOUTS, type AgentAdapter, type DetectTimeouts } from "./adapter";
import { createClaudeCodeAdapter } from "./claude-code";
import { createCodexAdapter } from "./codex";

/** VS Code puts a `copilot` on PATH that installs the real CLI interactively: it doesn't count. */
export function isVsCodeCopilotShim(path: string): boolean {
  return /[\\/]copilot-shim[\\/]/i.test(path);
}

/**
 * OpenCode allows every tool by default. Through BotDesk it asks before edits, commands and web
 * fetches, so the server's policy decides them (OpenCode reads OPENCODE_CONFIG_CONTENT as inline config,
 * above every config file). Project config files are switched off too (OPENCODE_DISABLE_PROJECT_CONFIG):
 * an agent's own `permission` in a project opencode.json would outrank this one.
 */
export const OPENCODE_PERMISSIONS = JSON.stringify({ permission: { edit: "ask", bash: "ask", webfetch: "ask" } });

export function createAgentAdapters({ timeouts = DETECT_TIMEOUTS }: { timeouts?: DetectTimeouts } = {}): Map<AgentId, AgentAdapter> {
  const adapters: AgentAdapter[] = [
    createClaudeCodeAdapter({ timeouts }),
    createCodexAdapter({ timeouts }),
    createAcpAdapter(
      { id: "opencode", name: "OpenCode", programs: ["opencode"], args: ["acp"], signInCommand: "opencode auth login", env: { OPENCODE_CONFIG_CONTENT: OPENCODE_PERMISSIONS, OPENCODE_DISABLE_PROJECT_CONFIG: "1" } },
      { timeouts },
    ),
    createAcpAdapter({ id: "antigravity", name: "Antigravity", programs: ["agy", "antigravity"], args: ["acp"], signInCommand: "agy" }, { timeouts }),
    createAcpAdapter({ id: "copilot", name: "Copilot CLI", programs: ["copilot"], args: ["--acp", "--stdio"], signInCommand: "copilot", reject: isVsCodeCopilotShim }, { timeouts }),
  ];
  return new Map(adapters.map((adapter) => [adapter.id, adapter]));
}
