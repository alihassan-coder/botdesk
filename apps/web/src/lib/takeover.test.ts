import { describe, expect, it } from "vitest";
import * as mock from "@/data/mock/fixtures";
import type { Bot, Desktop, LocalTurn } from "@/data/types";
import { localAgentModels } from "./local-agents";
import { takeoverChoices } from "./takeover";

const turn: LocalTurn = {
  id: "lt1", state: "waiting_limit", desktopId: "dk_ali_pc", desktopName: "Ali's PC", agent: "claude-code", agentName: "Claude Code", model: "opus",
};
const talent = mock.bots.find((b) => b.id === "b_talent")!;
const pc = mock.desktops[0];
const laptop: Desktop = { ...pc, id: "dk_laptop", name: "Work laptop" };
const choose = (patch: Partial<Parameters<typeof takeoverChoices>[0]> = {}) =>
  takeoverChoices({
    turn, bot: talent, team: mock.bots, desktops: mock.desktops, models: [...mock.models, ...localAgentModels(mock.desktops)],
    providers: mock.modelProviders, ...patch,
  });

describe("what could take over waiting work", () => {
  it("another agent that's ready on the same computer, never the one that stopped or one that's signed out", () => {
    expect(choose().agents).toEqual([{ modelId: "desktop:codex/default", name: "Codex", from: "Ali's PC", agent: "codex" }]);
  });

  it("when the computer is the one that's away, only one that's on can", () => {
    const away: LocalTurn = { ...turn, state: "queued", waitingReason: "offline" };
    expect(choose({ turn: away }).agents).toEqual([]); // its last report may still say it's on
    expect(choose({ turn: away, desktops: [pc, laptop] }).agents.map((a) => a.from)).toEqual(["Work laptop"]);
    expect(choose({ desktops: [{ ...pc, online: false }] }).agents).toEqual([]);
  });

  it("an agent on two computers is offered once, on the turn's own", () => {
    expect(choose({ desktops: [laptop, pc] }).agents.map((a) => a.from)).toEqual(["Ali's PC"]);
  });

  it("few provider models, the likeliest first: the stopped agent's maker, then what the team uses", () => {
    expect(choose().models.map((m) => `${m.name} (${m.from})`)).toEqual([
      "Claude Sonnet 5.5 (Anthropic)", "gpt-5.5 (OpenAI)", "xAI: Grok 4.5 (OpenRouter)", "DeepSeek: V4 (OpenRouter)",
    ]);
    const codex: LocalTurn = { ...turn, agent: "codex", agentName: "Codex" };
    expect(choose({ turn: codex }).models[0].name).toBe("gpt-5.5");
  });

  it("the bot's own backup comes before all of them", () => {
    const bot: Bot = { ...talent, backupModelId: "gemini:gemini-3-pro" };
    expect(choose({ bot }).models[0].name).toBe("gemini-3-pro");
  });

  it("with no team habits, one model from each provider; none from a key that stopped working", () => {
    const providers = mock.modelProviders.map((p) => (p.id === "openai" ? { ...p, status: "invalid" as const } : p));
    expect(choose({ team: [], providers }).models.map((m) => m.from)).toEqual(["Anthropic", "Google Gemini", "OpenRouter", "GPU box (vLLM)"]);
  });

  it("nothing connected, nothing offered", () => {
    expect(choose({ desktops: [], models: [], providers: [] })).toEqual({ agents: [], models: [] });
  });
});
