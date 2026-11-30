import { Gauge, TriangleAlert } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import type { BotToolPlugin } from "@/data/types";
import { aboutTokens, HEAVY_TOOLS_TOKENS, MAX_TOOLS, toolCount, toolWeight } from "@/lib/tool-weight";

/**
 * Above a bot's Tools, what its switched-on apps cost every message: more tools than models
 * accept (its messages fail) comes first; otherwise tool descriptions heavy enough to slow it down.
 * Nothing when neither.
 */
export function ToolsWeightNote({ botName, plugins }: { botName: string; plugins: BotToolPlugin[] }) {
  const tools = toolCount(plugins);
  if (tools.overLimit) return <TooManyTools botName={botName} count={tools.count} biggest={tools.biggest} />;
  const { total, heaviest } = toolWeight(plugins);
  if (total >= HEAVY_TOOLS_TOKENS) return <HeavyTools botName={botName} tokens={total} heaviest={heaviest} />;
  return null;
}

function TooManyTools({ botName, count, biggest }: { botName: string; count: number; biggest: BotToolPlugin[] }) {
  return (
    <Alert variant="destructive">
      <TriangleAlert />
      <AlertTitle>{botName} has {count} tools switched on: most models accept at most {MAX_TOOLS}</AlertTitle>
      <AlertDescription>
        Until some are off, {botName}&apos;s messages fail. Switch off the apps {botName} doesn&apos;t need (the biggest:{" "}
        {biggest.map((p) => `${p.name} (${p.tools.length})`).join(" and ")}).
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
