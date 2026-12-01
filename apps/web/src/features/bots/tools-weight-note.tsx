import { Gauge, Search } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import type { BotToolPlugin } from "@/data/types";
import { aboutTokens, HEAVY_TOOLS_TOKENS, toolCount, toolWeight } from "@/lib/tool-weight";

/**
 * Above a bot's Tools, what its switched-on apps cost every message. A bot with more tools than fit
 * in a message looks most of them up when it needs them (on-demand tools, ADR 0024): says so, and
 * which apps come that way. Otherwise, tool descriptions heavy enough to slow every message down.
 * Nothing when neither.
 */
export function ToolsWeightNote({ botName, plugins }: { botName: string; plugins: BotToolPlugin[] }) {
  const lookedUp = plugins.filter((p) => p.enabled && p.onDemand);
  const { total, heaviest } = toolWeight(plugins);
  if (lookedUp.length > 0) {
    return <OnDemandTools botName={botName} count={toolCount(plugins)} lookedUp={lookedUp} coreTokens={total} />;
  }
  if (total >= HEAVY_TOOLS_TOKENS) return <HeavyTools botName={botName} tokens={total} heaviest={heaviest} />;
  return null;
}

function OnDemandTools({ botName, count, lookedUp, coreTokens }: { botName: string; count: number; lookedUp: BotToolPlugin[]; coreTokens: number }) {
  const names = lookedUp.map((p) => p.name);
  const listed = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0];
  return (
    <Alert>
      <Search />
      <AlertTitle>{botName} has {count} tools, so it looks most of them up when it needs them</AlertTitle>
      <AlertDescription>
        Each message carries {botName}&apos;s core tools ({aboutTokens(coreTokens)}) and a few more: the ones it uses most and the ones the
        message needs. The rest of {listed} come when {botName} looks them up, so they don&apos;t slow every message down.
      </AlertDescription>
    </Alert>
  );
}

function HeavyTools({ botName, tokens, heaviest }: { botName: string; tokens: number; heaviest: BotToolPlugin[] }) {
  return (
    <Alert>
      <Gauge />
      <AlertTitle>{botName} sends {aboutTokens(tokens)} of tool descriptions with every message</AlertTitle>
      <AlertDescription>
        That makes replies slower and costlier, and too big for some free plans. Switch off the apps {botName} doesn&apos;t need
        (the heaviest: {heaviest.map((p) => p.name).join(" and ")}).
      </AlertDescription>
    </Alert>
  );
}
