import type { BotToolPlugin } from "@/data/types";

/** Above this, a bot's tools make every message noticeably slower and costlier (and too big for some free plans). */
export const HEAVY_TOOLS_TOKENS = 8_000;

/** "about 13,500 tokens": rounded, so it reads as the estimate it is. */
export function aboutTokens(tokens: number): string {
  const rounded = tokens >= 1_000 ? Math.round(tokens / 500) * 500 : Math.max(10, Math.round(tokens / 10) * 10);
  return `about ${rounded.toLocaleString("en-US")} tokens`;
}

/** The switched-on plugins' total of `size`, and the two that add the most. */
function sizeOf(plugins: BotToolPlugin[], size: (p: BotToolPlugin) => number): { total: number; biggest: BotToolPlugin[] } {
  const on = plugins.filter((p) => p.enabled && size(p) > 0);
  const total = on.reduce((sum, p) => sum + size(p), 0);
  const biggest = [...on].sort((a, b) => size(b) - size(a)).slice(0, 2);
  return { total, biggest };
}

/** What a bot's switched-on plugins add to every message, and the heaviest of them first. Plugins
 *  looked up when needed (on-demand tools) don't count: most of their tools don't go with every message. */
export function toolWeight(plugins: BotToolPlugin[]): { total: number; heaviest: BotToolPlugin[] } {
  const { total, biggest } = sizeOf(plugins.filter((p) => !p.onDemand), (p) => p.promptTokens ?? 0);
  return { total, heaviest: biggest };
}

/** How many tools a bot's switched-on plugins give it. */
export function toolCount(plugins: BotToolPlugin[]): number {
  return sizeOf(plugins, (p) => p.tools.length).total;
}
