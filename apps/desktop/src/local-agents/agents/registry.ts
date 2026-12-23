/*
 * The five local agents (contract, "Ids and names"): which program each is, how to sign in, and
 * which adapter drives it. Programs and argument lists are fixed here and nowhere else.
 */
import { TOOLS_SERVER } from "../bot-tools";
import type { AgentId } from "../types";
import { createAcpAdapter } from "./acp";
import { DETECT_TIMEOUTS, isAtLeast, type AgentAdapter, type DetectTimeouts } from "./adapter";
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
 *
 * `execute` is OpenCode 2's Code Mode, where the model writes a program that calls tools and fetches
 * from the web without a question: off. BotDesk's own tools are allowed, because its server decides them.
 */
const OPENCODE_CONFIG = { permission: { edit: "ask", bash: "ask", webfetch: "ask", execute: "deny", [`${TOOLS_SERVER}_*`]: "allow" } };

/**
 * OpenCode 2 puts the tools of an MCP server it gets through ACP behind Code Mode, and only its config
 * can say otherwise (`codemode`), so the bot's tools go in there. OpenCode 1 takes them through ACP.
 */
function openCodeTools(version: string | null, { url, timeoutMs }: { url: string; timeoutMs: number }): Record<string, string> | null {
  if (!isAtLeast(version, [2])) return null;
  const server = { type: "remote", url, oauth: false, codemode: false, timeout: { execution: timeoutMs } };
  return { OPENCODE_CONFIG_CONTENT: JSON.stringify({ ...OPENCODE_CONFIG, mcp: { servers: { [TOOLS_SERVER]: server } } }) };
}

/** OpenCode 2 before 2.0.25 keeps a session's first model list, so a provider that takes a moment is never in it. */
function openCodeAdvice(version: string | null): string | null {
  return isAtLeast(version, [2]) && !isAtLeast(version, [2, 0, 25]) ? "Update OpenCode to see every model you set up in it" : null;
}

/** Antigravity ends a tool call after 180 s and Copilot after 30 s; ACP has no way to raise that. */
const ANTIGRAVITY_HOLD_MS = 120_000;
const COPILOT_HOLD_MS = 20_000;

export function createAgentAdapters({ timeouts = DETECT_TIMEOUTS }: { timeouts?: DetectTimeouts } = {}): Map<AgentId, AgentAdapter> {
  const adapters: AgentAdapter[] = [
    createClaudeCodeAdapter({ timeouts }),
    createCodexAdapter({ timeouts }),
    createAcpAdapter(
      {
        id: "opencode",
        name: "OpenCode",
        programs: ["opencode"],
        args: ["acp"],
        signInCommand: "opencode auth login",
        env: { OPENCODE_CONFIG_CONTENT: JSON.stringify(OPENCODE_CONFIG), OPENCODE_DISABLE_PROJECT_CONFIG: "1" },
        toolsEnv: openCodeTools,
        modelsComeLate: true,
        advice: openCodeAdvice,
      },
      { timeouts },
    ),
    createAcpAdapter(
      { id: "antigravity", name: "Antigravity", programs: ["agy", "antigravity"], args: ["acp"], signInCommand: "agy", toolHoldMs: ANTIGRAVITY_HOLD_MS, asksForBotTools: true },
      { timeouts },
    ),
    createAcpAdapter(
      { id: "copilot", name: "Copilot CLI", programs: ["copilot"], args: ["--acp", "--stdio"], signInCommand: "copilot", reject: isVsCodeCopilotShim, toolHoldMs: COPILOT_HOLD_MS, asksForBotTools: true },
      { timeouts },
    ),
  ];
  return new Map(adapters.map((adapter) => [adapter.id, adapter]));
}
