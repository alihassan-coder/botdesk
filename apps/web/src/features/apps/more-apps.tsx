import type { ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { useIsDemo } from "@/data/store";
import { OfficialMcpServers } from "./official-mcp-servers";
import { ServerConnectors } from "./server-connectors";

/**
 * Every other app, closed until asked for, with an honest line about what they take: a key or an app an
 * owner or admin makes first, and tools nobody has checked for this team yet. `children`: the demo's cards.
 */
export function MoreApps({ children }: { children?: ReactNode }) {
  const isDemo = useIsDemo();
  return (
    <Collapsible className="group/more flex flex-col rounded-2xl border border-dashed">
      <CollapsibleTrigger className="flex items-start gap-3 rounded-2xl p-4 text-left outline-none hover:bg-muted/50 focus-visible:ring-3 focus-visible:ring-ring/50">
        <ChevronRight className="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none group-data-[state=open]/more:rotate-90" aria-hidden />
        <span>
          <span className="block text-sm font-semibold">More apps</span>
          <span className="block text-sm text-pretty text-muted-foreground">
            Slack, Notion, GitHub, Google Calendar and others. They take more setting up, and we haven&apos;t tried every one ourselves.
          </span>
        </span>
      </CollapsibleTrigger>
      <CollapsibleContent className="flex flex-col gap-8 px-4 pt-2 pb-4">
        {isDemo ? <div className="grid gap-3 md:grid-cols-2">{children}</div> : <ServerConnectors part="more" />}
        <OfficialMcpServers />
      </CollapsibleContent>
    </Collapsible>
  );
}
