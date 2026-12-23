import { LOCAL_AGENT_NAMES } from "@/lib/local-agents";

/*
 * "What do you have?": the ways to give BotDesk's bots an AI, in plain words. Only what's true today:
 * a tool on your computer works through the desktop app, on your own sign-in, while the app is open
 * (ADR 0033), and what can't go on waits (ADR 0040); a key works on the server, so also with your computer off.
 */

export interface AiChoice {
  id: string;
  name: string;
  /** What you do, what you pay and when the bots can work. */
  setUp: string;
  cost: string;
  when: string;
  /** The step to take now. */
  next: "desktop" | "sign-up" | "demo";
}

const ON_YOUR_COMPUTER = "While that computer is on and the BotDesk app is open. If it isn't, or your plan runs out, the work waits and carries on later.";

const tool = (id: "claude-code" | "codex" | "opencode", cost: string): AiChoice => ({
  id,
  name: LOCAL_AGENT_NAMES[id],
  setUp: `Get the BotDesk app for your computer. It finds ${LOCAL_AGENT_NAMES[id]} there and works through it, signed in as you. BotDesk never sees your sign-in.`,
  cost,
  when: ON_YOUR_COMPUTER,
  next: "desktop",
});

export const AI_CHOICES: AiChoice[] = [
  tool("claude-code", "What you already pay for Claude Code. BotDesk adds nothing."),
  tool("codex", "What you already pay for Codex. BotDesk adds nothing."),
  tool("opencode", "What you already pay in OpenCode, which has some free models for now. BotDesk adds nothing."),
  {
    id: "key",
    name: "An API key",
    setUp: "Paste it in Settings. Keys from Anthropic, OpenAI, Google Gemini, OpenRouter and Groq work.",
    cost: "The AI company bills you for what the bots use. Give each bot a monthly limit, and it stops there.",
    when: "Any time, also with your computer off.",
    next: "sign-up",
  },
  {
    id: "nothing",
    name: "Nothing yet",
    setUp: "Look around in the demo first. After that, OpenCode has some free models for now, and Google Gemini and Groq give out keys with a free tier.",
    cost: "Nothing to start with.",
    when: "The demo works right now, in this browser, with sample data.",
    next: "demo",
  },
];
