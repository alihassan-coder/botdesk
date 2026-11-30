import { describe, expect, it } from "vitest";
import type { BotToolPlugin } from "@/data/types";
import { aboutTokens, toolCount, toolWeight } from "./tool-weight";

const plugin = (pluginId: string, promptTokens: number, enabled = true): BotToolPlugin => ({
  pluginId, name: pluginId, description: "", authType: null, enabled, connectionId: null, tools: [], promptTokens,
});

describe("tool weight", () => {
  it("rounds so it reads as an estimate", () => {
    expect(aboutTokens(13_472)).toBe("about 13,500 tokens");
    expect(aboutTokens(1_180)).toBe("about 1,000 tokens");
    expect(aboutTokens(81)).toBe("about 80 tokens");
    expect(aboutTokens(3)).toBe("about 10 tokens");
  });

  it("adds up only the apps that are on, heaviest first", () => {
    const { total, heaviest } = toolWeight([plugin("github", 13_000), plugin("notion", 4_500), plugin("jira", 9_000, false), plugin("files", 160)]);
    expect(total).toBe(17_660);
    expect(heaviest.map((p) => p.pluginId)).toEqual(["github", "notion"]);
  });
});

describe("tool count", () => {
  const withTools = (pluginId: string, count: number, enabled = true): BotToolPlugin => ({
    ...plugin(pluginId, 100, enabled),
    tools: Array.from({ length: count }, (_, i) => ({ name: `${pluginId}.t${i}`, title: "", description: "", risk: "read" as const })),
  });

  it("counts the tools of the apps that are on, and names the biggest", () => {
    const { count, biggest, overLimit } = toolCount([withTools("notion", 77), withTools("github", 46), withTools("jira", 26, false), withTools("computer", 22)]);
    expect(count).toBe(145);
    expect(overLimit).toBe(true); // most models take at most 128
    expect(biggest.map((p) => p.pluginId)).toEqual(["notion", "github"]);
  });

  it("is within the limit at 128", () => {
    expect(toolCount([withTools("a", 100), withTools("b", 28)]).overLimit).toBe(false);
  });
});
