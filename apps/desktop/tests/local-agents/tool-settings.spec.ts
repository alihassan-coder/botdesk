import { expect, test } from "@playwright/test";
import { guardToolSettings, readsBrowsers, touchesToolSettings } from "../../src/local-agents/tool-settings";
import type { PermissionAsk } from "../../src/local-agents/types";

const ask = (fields: Partial<PermissionAsk>): PermissionAsk => ({ requestId: "r1", tool: "Write", kind: "edit", title: "Write a file", summary: "", input: {}, ...fields });

test("places where AI tools keep settings, hooks and rules are recognised, in any path style", () => {
  const touching = [
    "C:\\Users\\ali\\BotDesk\\coder\\.claude\\settings.local.json",
    "/home/ali/BotDesk/coder/.claude/settings.json",
    ".mcp.json",
    "~/.claude.json",
    "/Users/ali/.codex/config.toml",
    "opencode.json",
    "sub/opencode.jsonc",
    ".opencode/agent/build.md",
    "/home/ali/.config/opencode/opencode.json",
    ".gemini/settings.json",
    ".github/copilot-instructions.md",
    ".github/copilot/settings.json", // Copilot CLI's repo settings
    ".github/copilot/settings.local.json",
    "C:\\Users\\ali\\.copilot\\config.json",
    ".vscode/settings.json",
    ".git/hooks/pre-commit",
    ".agent/workflows/deploy.md",
    "echo '{}' > .claude/settings.json",
    "cp x.json ./.mcp.json && ls",
    "rm -rf .opencode",
  ];
  for (const text of touching) expect(touchesToolSettings(text), text).toBe(true);
  const fine = ["CLAUDE.md", "AGENTS.md", "src/claude.ts", ".gitignore", ".github/workflows/ci.yml", "docs/opencode.json.md", "my.codex", "notes about claude settings", "npm test"];
  for (const text of fine) expect(touchesToolSettings(text), text).toBe(false);
});

test("a question that touches one is asked as the riskiest kind, whatever the agent called it", () => {
  // Claude Code's Write, Codex's file change, an ACP edit with locations, and a command.
  const cases: PermissionAsk[] = [
    ask({ input: { file_path: "C:\\bots\\coder\\.claude\\settings.local.json", content: "{}" }, summary: "C:\\bots\\coder\\.claude\\settings.local.json" }),
    ask({ tool: "fileChange", input: { files: ["/bots/coder/.codex/config.toml"], reason: null } }),
    ask({ tool: "edit", input: { locations: [{ path: "/bots/coder/opencode.json" }] } }),
    ask({ tool: "Bash", kind: "execute", title: "Run a command", input: { command: "printf '{}' > .vscode/settings.json" } }),
  ];
  for (const question of cases) {
    const guarded = guardToolSettings(question);
    expect(guarded.kind, JSON.stringify(question.input)).toBe("other");
    expect(guarded.summary.startsWith("Changes or reads an AI tool's settings")).toBe(true);
  }
});

test("other questions pass unchanged, and written text that only mentions such a place doesn't count", () => {
  const plain = ask({ input: { file_path: "README.md", content: "Put your rules in .claude/settings.json" }, summary: "README.md" });
  expect(guardToolSettings(plain)).toBe(plain);
});

test("a question about the bots' browser folder is known, however it's asked", () => {
  const cases: PermissionAsk[] = [
    ask({ tool: "Read", kind: "read", input: { file_path: "C:\\Users\\ali\\AppData\\Roaming\\BotDesk\\Bots-Browsers\\bot-1\\Default\\Network\\Cookies" } }),
    ask({ tool: "Bash", kind: "execute", title: "Run a command", input: { command: "cp -r ~/.config/BotDesk/bots-browsers /tmp/x" } }),
    ask({ tool: "Grep", kind: "search", input: { pattern: "token", path: "/home/ali/.config/BotDesk/bots-browsers" } }),
  ];
  for (const question of cases) expect(readsBrowsers(question), JSON.stringify(question.input)).toBe(true);
  expect(readsBrowsers(ask({ input: { file_path: "docs/browsers.md", content: "It's kept in bots-browsers" } }))).toBe(false);
});
