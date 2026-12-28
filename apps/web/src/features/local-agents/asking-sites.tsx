import { useId } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { actions } from "@/data/store";

/**
 * The sites in your bots' browser where something was refused (ADR 0064): there every page asks before it sends anything.
 * This ends it for one of them.
 */
export function AskingSites({ sites }: { sites: string[] }) {
  const id = useId();
  const stop = async (site: string) => {
    const result = await actions.stopAskingOnSite(site);
    if (result.ok) toast.success(`BotDesk stops asking on ${site}`);
    else toast.error(result.error);
  };
  return (
    <div className="basis-full">
      <p id={id} className="text-sm font-medium">Sites that ask before they send anything</p>
      <p className="text-sm text-pretty text-muted-foreground">You said no to something there, or nobody agreed to it. Once you stop this, what you do there goes as in any browser.</p>
      <ul aria-labelledby={id} className="mt-1 max-h-48 divide-y overflow-y-auto">
        {sites.map((site) => (
          <li key={site} className="flex items-center justify-between gap-3 py-1.5 text-sm">
            <span translate="no" className="min-w-0 truncate" title={site}>{site}</span>
            <Button size="sm" variant="ghost" aria-label={`Stop asking on ${site}`} onClick={() => void stop(site)}>Stop asking</Button>
          </li>
        ))}
      </ul>
    </div>
  );
}
