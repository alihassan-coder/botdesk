import { expect, test } from "@playwright/test";
import type { AgentAdapter } from "../../src/local-agents/agents/adapter";
import { createAgentAdapters, OPENCODE_PERMISSIONS } from "../../src/local-agents/agents/registry";
import { detectAgents } from "../../src/local-agents/detection";
import { fakeEnv, QUICK, recorder } from "./helpers";

test("every agent is checked at once, and each gets one of the four states", async () => {
  const record = recorder();
  const env = fakeEnv(
    {
      claude: { path: "/fake/bin/claude", fixture: "fake-claude.js" },
      codex: { path: "/fake/bin/codex", fixture: "fake-codex.js" },
      opencode: { path: "/fake/bin/opencode", fixture: "fake-acp.js" },
      // Only VS Code's shim: Copilot CLI isn't really installed.
      copilot: { path: "C:\\Program Files\\Microsoft VS Code\\bin\\copilot-shim\\copilot.exe" },
    },
    { FAKE_CLAUDE_AUTH: "out", FAKE_RECORD: record.file },
  );
  const started = Date.now();
  const agents = await detectAgents(createAgentAdapters({ timeouts: QUICK }), env);
  record.remove();

  expect(agents.map((a) => [a.id, a.status])).toEqual([
    ["claude-code", "signed_out"],
    ["codex", "ready"],
    ["opencode", "ready"],
    ["antigravity", "not_installed"],
    ["copilot", "not_installed"],
  ]);
  expect(agents.map((a) => a.signInCommand)).toEqual(["claude", "codex login", "opencode auth login", "agy", "copilot"]);
  expect(Date.now() - started).toBeLessThan(15_000);
});

test("OpenCode is started asking before edits, commands and web fetches, with config files in the bot's folder ignored", async () => {
  const record = recorder();
  const env = fakeEnv({ opencode: { path: "/fake/bin/opencode", fixture: "fake-acp.js" } }, { FAKE_RECORD: record.file });
  await detectAgents(createAgentAdapters({ timeouts: QUICK }), env);
  const started = record.lines().find((l) => l.started);
  record.remove();
  expect(JSON.parse(String(started?.opencodeConfig))).toEqual({ permission: { edit: "ask", bash: "ask", webfetch: "ask" } });
  // A project opencode.json can give an agent its own permissions, which outrank these: none are read.
  expect(started?.opencodeProjectConfigOff).toBe("1");
  expect(OPENCODE_PERMISSIONS).toBe(String(started?.opencodeConfig));
});

test("a check that throws or never ends is an error, and the others still come back", async () => {
  const adapters = new Map<string, AgentAdapter>([
    ["claude-code", { id: "claude-code", name: "Claude Code", detect: () => Promise.reject(new Error("boom")), runTurn: () => Promise.reject(new Error("unused")) }],
    ["codex", { id: "codex", name: "Codex", detect: () => new Promise(() => undefined), runTurn: () => Promise.reject(new Error("unused")) }],
  ]) as Map<"claude-code" | "codex", AgentAdapter>;
  const agents = await detectAgents(adapters, fakeEnv({}), 300);
  expect(agents).toEqual([
    expect.objectContaining({ id: "claude-code", status: "error", detail: "The check failed: boom" }),
    expect.objectContaining({ id: "codex", status: "error", detail: "The check took too long." }),
  ]);
});
