import type { BotToolPlugin } from "@/data/types";

/** Above this, a bot's tools make every message noticeably slower and costlier (and too big for some free plans). */
export const HEAVY_TOOLS_TOKENS = 8_000;

/** Most models (OpenAI's, Groq's) refuse a call with more tools than this; every message then fails. */
export const MAX_TOOLS = 128;

/** "about 13,500 tokens": rounded, so it reads as the estimate it is. */
export function aboutTokens(tokens: number): string {
  const rounded = tokens >= 1_000 ? Math.round(tokens / 500) * 500 : Math.max(10, Math.round(tokens / 10) * 10);
  return `about ${rounded.toLocaleString("en-US")} tokens`;
}

/** The switched-on apps' total of `size`, and the two that add the most. */
function sizeOf(plugins: BotToolPlugin[], size: (p: BotToolPlugin) => number): { total: number; biggest: BotToolPlugin[] } {
  const on = plugins.filter((p) => p.enabled && size(p) > 0);
  const total = on.reduce((sum, p) => sum + size(p), 0);
  const biggest = [...on].sort((a, b) => size(b) - size(a)).slice(0, 2);
  return { total, biggest };
}

/** What a bot's switched-on apps add to every message, and the heaviest of them first. */
export function toolWeight(plugins: BotToolPlugin[]): { total: number; heaviest: BotToolPlugin[] } {
  const { total, biggest } = sizeOf(plugins, (p) => p.promptTokens ?? 0);
  return { total, heaviest: biggest };
}

/** How many tools a bot's switched-on apps give it, the two that give the most, and whether that's over MAX_TOOLS. */
export function toolCount(plugins: BotToolPlugin[]): { count: number; biggest: BotToolPlugin[]; overLimit: boolean } {
  const { total, biggest } = sizeOf(plugins, (p) => p.tools.length);
  return { count: total, biggest, overLimit: total > MAX_TOOLS };
}
