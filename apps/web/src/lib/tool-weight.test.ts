import { describe, expect, it } from "vitest";
import type { BotToolPlugin } from "@/data/types";
import { aboutTokens, toolWeight } from "./tool-weight";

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
