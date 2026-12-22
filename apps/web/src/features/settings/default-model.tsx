import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { actions, useDefaultModel, useModelProblems, useModels, useModelsLoading, useOrg } from "@/data/store";
import type { DefaultModel as Today } from "@/data/types";
import { Skeleton } from "@/components/ui/skeleton";
import { ModelPicker } from "@/features/bots/model-picker";

const PICKER_ID = "default-model";

/**
 * Settings → Models & keys: the model of every bot that has none of its own (ADR 0046). Owners and
 * admins choose it, or let BotDesk pick from what's connected; members see which it is today.
 */
export function DefaultModelSetting({ canManage }: { canManage: boolean }) {
  const today = useDefaultModel();
  const { defaultModelId } = useOrg();
  const nothingToPick = useModels().length === 0;
  const loading = useModelsLoading();
  const didntLoad = useModelProblems().length > 0;
  const [saving, setSaving] = useState(false);

  if (loading && !today && nothingToPick) return <Skeleton className="h-16 rounded-2xl" aria-label="Loading the default model" />;
  if (!today && nothingToPick && didntLoad) {
    return (
      <p className="rounded-2xl border border-dashed p-4 text-sm text-pretty text-muted-foreground">
        The models didn&apos;t load, so we can&apos;t say which one bots use right now. The list below says why.
      </p>
    );
  }
  if (!today && nothingToPick) {
    return (
      <p className="rounded-2xl border border-dashed p-4 text-sm text-pretty text-muted-foreground">
        There&apos;s no AI model to use yet, so bots can&apos;t answer. Add a key below, or{" "}
        <Link href="/settings/local-agents" className="font-medium text-foreground underline underline-offset-4">use a plan you already have</Link>.
      </p>
    );
  }

  const choose = async (modelId: string) => {
    setSaving(true);
    const result = await actions.setDefaultModel(modelId || null);
    setSaving(false);
    if (result.ok) toast.success(modelId ? "Changed the default model" : "BotDesk picks the default model now");
    else toast.error(result.error);
  };

  return (
    <div className="flex max-w-md flex-col gap-2" aria-busy={saving || undefined}>
      {canManage ? (
        <>
          <label htmlFor={PICKER_ID} className="sr-only">Default model</label>
          <ModelPicker id={PICKER_ID} value={defaultModelId ?? ""} onChange={(id) => void choose(id)} emptyLabel="Let BotDesk pick" describedBy={`${PICKER_ID}-today`} />
        </>
      ) : (
        <p className="font-medium">{today?.name ?? "None yet"}</p>
      )}
      <p id={`${PICKER_ID}-today`} role="status" className="text-sm text-pretty text-muted-foreground">{meaning(today, defaultModelId)}</p>
    </div>
  );
}

/** What the setting comes to today, in a sentence. */
function meaning(today: Today | null, chosenId: string | null): string {
  if (!today) return "Nobody can use this one right now, so bots without a model can't answer.";
  if (today.source === "your_plan") return `There's no key yet, so bots answer you with your own ${today.name}, and teammates with theirs.`;
  if (chosenId && today.id !== chosenId) return `The one you chose can't be used right now, so bots answer with ${today.name}.`;
  if (today.source === "picked") return `Today that's ${today.name}, the best of what's connected.`;
  return `Bots without a model of their own answer with ${today.name}.`;
}
