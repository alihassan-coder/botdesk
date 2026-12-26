/*
 * Where AI tools keep their settings, hooks, rules and MCP servers, and git's own files. An agent that
 * writes there could let itself, or its next turn, skip BotDesk's questions (an allow rule, a hook, an
 * auto-run workflow). So a permission question that touches one is asked as "other", the riskiest kind,
 * whatever the agent called it. Reading counts too: these places also hold the tools' sign-ins, and
 * BotDesk's own (the command keeps its link in a file). So do the command's program and what starts it: it's
 * the one that asks.
 *
 * Where the bots' browsers keep what the person is signed in to (ADR 0064) nobody is asked about: that's always a no.
 */
import { cut } from "./agents/adapter";
import type { PermissionAsk } from "./types";

/** Folders, by name, anywhere in a path. */
const FOLDERS = [".claude", ".codex", ".opencode", ".gemini", ".copilot", ".vscode", ".git", ".agent", ".agents", "botdesk/program", ".local/share/botdesk", ".local/bin/botdesk"];
/** Files, by name. */
const FILES = [".mcp.json", ".claude.json", "opencode.json", "opencode.jsonc", "botdesk-link.json"];
/** Paths that start like these. */
const PREFIXES = [".github/copilot-", ".github/copilot/", ".config/opencode/", ".config/opencode", ".config/botdesk/", ".config/botdesk", "systemd/user/botdesk", "LaunchAgents/dev.botdesk"];

/** Input fields that name files, folders or commands; written content isn't read. */
const PATH_KEYS = new Set(["file_path", "filePath", "notebook_path", "path", "paths", "files", "locations", "command", "cmd", "cwd", "grantRoot", "target", "destination", "source", "old_path", "new_path", "uri"]);

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const BEFORE = String.raw`(?:^|[\s"'=:;|&(<>/~])`;
const AFTER = String.raw`(?=$|[\s"'\`;|&)<>,/])`;
const PATTERN = new RegExp(
  [...FOLDERS.map((name) => `${BEFORE}${escape(name)}${AFTER}`), ...FILES.map((name) => `${BEFORE}${escape(name)}${AFTER}`), ...PREFIXES.map((prefix) => `${BEFORE}${escape(prefix)}`)].join("|"),
  "i",
);

/** Whether a path or a command names one of those places. Backslashes count as slashes. */
export function touchesToolSettings(text: string): boolean {
  return PATTERN.test(text.replace(/\\+/g, "/"));
}

/** The question as BotDesk asks it: "other" when it touches an AI tool's settings, else unchanged. */
export function guardToolSettings(ask: PermissionAsk): PermissionAsk {
  const texts = [ask.title, ask.summary, ...pathStrings(ask.input, false, 0)];
  if (!texts.some(touchesToolSettings)) return ask;
  return { ...ask, kind: "other", summary: cut(`Changes or reads an AI tool's settings, hooks or git files. ${ask.summary}`.trim(), 2_000) };
}

/** The folder with the bots' browsers, in BotDesk's own (`index.ts`). */
export const BROWSERS_FOLDER = "bots-browsers";

/** Whether a question is about what's in there. An agent that doesn't ask before it reads isn't stopped by this. */
export function readsBrowsers(ask: PermissionAsk): boolean {
  return [ask.title, ask.summary, ...pathStrings(ask.input, false, 0)].some((text) => text.toLowerCase().includes(BROWSERS_FOLDER));
}

/** The strings under path-like keys (or all strings, once under one), a few levels deep. */
function pathStrings(value: unknown, underPathKey: boolean, depth: number): string[] {
  if (depth > 5) return [];
  if (typeof value === "string") return underPathKey ? [value] : [];
  if (Array.isArray(value)) return value.slice(0, 100).flatMap((item) => pathStrings(item, underPathKey, depth + 1));
  if (value && typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .slice(0, 100)
      .flatMap(([key, item]) => pathStrings(item, underPathKey || PATH_KEYS.has(key), depth + 1));
  }
  return [];
}
