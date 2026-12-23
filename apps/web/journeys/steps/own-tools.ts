import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { STAND_IN_AI_URL } from "../addresses";
import type { AiAccount } from "./ai";

/** An AI tool people have on their computer already, with an AI company of its own: here, the stand-in's account. */
export type OwnTool = {
  /** What BotDesk calls it. */
  name: string;
  /** Its program's folder in JOURNEYS_OWN_TOOLS. */
  folder: string;
  /** A model of its own to give a bot, as BotDesk lists it. */
  model: RegExp;
  /** Sets it up in a person's home folder, as they would, and says what it finds in its environment. */
  setUp(home: string, ai: AiAccount): Record<string, string>;
  /** How its model asks for a command, and for one of BotDesk's own tools. */
  runs(command: string): { use: string; with: Record<string, unknown> };
  botDeskTool(name: string): string;
};

const claudeCode: OwnTool = {
  name: "Claude Code",
  folder: "claude-code",
  model: /Claude Code · Sonnet/,
  setUp: (home, ai) => ({
    CLAUDE_CONFIG_DIR: join(home, ".claude"),
    ANTHROPIC_BASE_URL: STAND_IN_AI_URL,
    ANTHROPIC_API_KEY: ai.key,
    // It calls nobody but the stand-in: no telemetry, error reports or updates.
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
    DISABLE_AUTOUPDATER: "1",
  }),
  runs: (command) => ({ use: "Bash", with: { command, description: "Runs a command" } }),
  botDeskTool: (name) => `mcp__botdesk_tools__${name}`,
};

const openCode: OwnTool = {
  name: "OpenCode",
  folder: "opencode",
  model: /Stand-in large/,
  setUp(home, ai) {
    const folder = join(home, ".config", "opencode");
    mkdirSync(folder, { recursive: true });
    const standIn = {
      name: "Stand-in AI",
      package: "@opencode/ai/providers/openai-compatible",
      settings: { baseURL: `${STAND_IN_AI_URL}/v1`, apiKey: ai.key },
      models: { "stand-in-large": { name: "Stand-in large" } },
    };
    writeFileSync(join(folder, "opencode.json"), JSON.stringify({ model: "stand-in/stand-in-large", providers: { "stand-in": standIn } }, null, 2));
    return {};
  },
  runs: (command) => ({ use: "shell", with: { command } }),
  botDeskTool: (name) => `botdesk_tools_${name}`,
};

export const OWN_TOOLS = [claudeCode, openCode];
