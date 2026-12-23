import { describe, expect, it } from "vitest";
import type { Desktop, LocalAgent } from "@/data/types";
import { formatElapsed, isLocalModel, localAgentModels, localModelLabel, parseLocalModel } from "./local-agents";

const agent = (patch: Partial<LocalAgent>): LocalAgent => ({
  id: "claude-code", name: "Claude Code", version: "2.1.347", status: "ready", detail: null, signInCommand: "claude", usesApiKey: false, models: [], ...patch,
});
const desktop = (id: string, agents: LocalAgent[]): Desktop => ({
  id, name: id, platform: "win32", appVersion: "0.2.0", alwaysOn: false, online: true, createdAt: "2026-12-18T09:00:00Z", tokenHint: "abcd", agents,
});

describe("local agent models (desktop:<agent>/<model>)", () => {
  it("tells them apart from other models and splits at the first slash after the agent", () => {
    expect(isLocalModel("desktop:claude-code/sonnet")).toBe(true);
    expect(isLocalModel("anthropic:claude-sonnet-5-5")).toBe(false);
    expect(isLocalModel("")).toBe(false);
    expect(parseLocalModel("desktop:opencode/opencode/big-pickle")).toEqual({ agent: "opencode", model: "opencode/big-pickle" });
    expect(parseLocalModel("desktop:codex")).toBeNull();
    expect(parseLocalModel("openai:gpt-5.5")).toBeNull();
  });

  it("names one that isn't in the list by its tool, so a bot's choice reads well before its desktop is linked", () => {
    expect(localModelLabel("desktop:claude-code/sonnet")).toBe("Claude Code · sonnet");
    expect(localModelLabel("desktop:codex/default")).toBe("Codex · Default");
    expect(localModelLabel("desktop:some-tool/x")).toBe("some-tool · x");
  });

  it("lists every ready tool's models once, across desktops, as the API does", () => {
    const models = localAgentModels([
      desktop("d1", [
        agent({ models: [{ id: "default", name: "Default" }, { id: "sonnet", name: "Sonnet" }] }),
        agent({ id: "opencode", name: "OpenCode", status: "signed_out", models: [{ id: "x", name: "X" }] }),
      ]),
      desktop("d2", [agent({ models: [{ id: "sonnet", name: "Sonnet" }, { id: "opus", name: "Opus" }] })]),
    ]);
    expect(models).toEqual([
      { id: "desktop:claude-code/default", provider: "desktop", name: "Claude Code · Default" },
      { id: "desktop:claude-code/sonnet", provider: "desktop", name: "Claude Code · Sonnet" },
      { id: "desktop:claude-code/opus", provider: "desktop", name: "Claude Code · Opus" },
    ]);
  });
});

describe("formatElapsed", () => {
  it("reads like a stopwatch", () => {
    expect(formatElapsed(0)).toBe("0:00");
    expect(formatElapsed(72_000)).toBe("1:12");
    expect(formatElapsed(605_400)).toBe("10:05");
    expect(formatElapsed(3_723_000)).toBe("1:02:03");
    expect(formatElapsed(-5_000)).toBe("0:00");
  });
});
