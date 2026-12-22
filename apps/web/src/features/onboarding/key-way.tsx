import { Plus } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { actions, useModelProviders, useModelsLoading } from "@/data/store";
import { AddKeyDialog } from "@/features/settings/add-key-dialog";
import { ProviderIcon } from "@/features/settings/provider-icon";

/** "Paste an API key": the providers, each with the same dialog as Settings → Models & keys, which tests the key at once. */
export function KeyWay() {
  const providers = useModelProviders().filter((p) => p.kind !== "custom");
  const loading = useModelsLoading();

  if (providers.length === 0) {
    return loading ? (
      <Skeleton className="h-48 rounded-2xl" aria-label="Loading the providers" />
    ) : (
      <p className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-dashed p-4 text-sm text-muted-foreground">
        The providers didn&apos;t load.
        <Button size="sm" variant="outline" onClick={() => void actions.loadModels({ refresh: true })}>Try again</Button>
      </p>
    );
  }
  return (
    <>
      <ul className="divide-y rounded-2xl border" aria-label="Providers">
        {providers.map((p) => (
          <li key={p.id} className="flex items-center gap-3 p-3">
            <ProviderIcon kind={p.kind} />
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">{p.name}</p>
              <p className="text-xs text-pretty text-muted-foreground">{p.hint}</p>
            </div>
            {p.connected ? (
              <Badge variant="secondary">Connected</Badge>
            ) : (
              <AddKeyDialog provider={p} trigger={
                <Button size="sm" variant="outline" aria-label={`Add key for ${p.name}`}><Plus /> Add key</Button>
              } />
            )}
          </li>
        ))}
      </ul>
      <p className="text-sm text-pretty text-muted-foreground">
        No key yet? Google Gemini and Groq have a free tier, and OpenRouter has some free models.
      </p>
    </>
  );
}
