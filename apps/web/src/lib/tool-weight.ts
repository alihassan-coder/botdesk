import type { BotToolPlugin } from "@/data/types";

/** Above this, a bot's tools make every message noticeably slower and costlier (and too big for some free plans). */
export const HEAVY_TOOLS_TOKENS = 8_000;

/** "about 13,500 tokens": rounded, so it reads as the estimate it is. */
export function aboutTokens(tokens: number): string {
  const rounded = tokens >= 1_000 ? Math.round(tokens / 500) * 500 : Math.max(10, Math.round(tokens / 10) * 10);
  return `about ${rounded.toLocaleString("en-US")} tokens`;
}

/** What a bot's switched-on apps add to every message, and the heaviest of them first. */
export function toolWeight(plugins: BotToolPlugin[]): { total: number; heaviest: BotToolPlugin[] } {
  const on = plugins.filter((p) => p.enabled && (p.promptTokens ?? 0) > 0);
  const total = on.reduce((sum, p) => sum + (p.promptTokens ?? 0), 0);
  const heaviest = [...on].sort((a, b) => (b.promptTokens ?? 0) - (a.promptTokens ?? 0)).slice(0, 2);
  return { total, heaviest };
}
