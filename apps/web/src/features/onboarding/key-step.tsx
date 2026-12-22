import { useEffect, useState } from "react";
import { Check } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { actions, useDefaultModel, useLocalAgentsBridge, useModelProblems, useModelProviders, useModelsLoading } from "@/data/store";
import type { DefaultModel } from "@/data/types";
import { isLocalModel } from "@/lib/local-agents";
import { AiWays, type AiWay } from "./ai-ways";
import { KeyWay } from "./key-way";
import { PlanWay } from "./plan-way";
import { StepFrame } from "./step-frame";

/**
 * Step 2: the AI bots think with, in either of two equal ways: a plan you already have (through the
 * desktop app) or an API key. Continue unlocks once a bot really has a model to answer with, which
 * the API says (`useDefaultModel`), so the bot hired next is sure to answer.
 */
export function KeyStep({ onNext }: { onNext: () => void }) {
  const ready = useDefaultModel();
  const didntLoad = useModelProblems().length > 0;
  const loading = useModelsLoading();
  const [chosen, setChosen] = useState<AiWay | null>(null);
  const suggested = useSuggestedWay();
  const way = chosen ?? suggested;

  // Back from another tab, where a computer was linked or a key added: look again.
  useEffect(() => {
    const look = () => void actions.loadModels();
    window.addEventListener("focus", look);
    return () => window.removeEventListener("focus", look);
  }, []);

  return (
    <StepFrame
      title="Connect an AI"
      description="Bots think with an AI model that you bring. Pick the one you have; you can add the other later."
      onSkip={onNext}
      skipLabel="Skip for now"
      action={<Button onClick={onNext} disabled={!ready}>Continue</Button>}
    >
      <AiWays value={way} onChange={setChosen} />
      {way === "plan" && <PlanWay />}
      {way === "key" && <KeyWay />}
      <p role="status" className="flex items-start gap-2 text-sm text-pretty empty:hidden">
        {ready && (
          <>
            <Check className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
            {readyWords(ready)}
          </>
        )}
      </p>
      {!ready && didntLoad && (
        <Alert>
          <AlertDescription className="flex flex-wrap items-center gap-2">
            We couldn&apos;t check which models your bots can use.
            <Button size="sm" variant="outline" disabled={loading} onClick={() => void actions.loadModels({ refresh: true })}>Try again</Button>
          </AlertDescription>
        </Alert>
      )}
    </StepFrame>
  );
}

/** Open the way that's already under way: a connected key, or the desktop app around this page. Otherwise neither. */
function useSuggestedWay(): AiWay | null {
  const hasKey = useModelProviders().some((p) => p.connected);
  const inTheApp = useLocalAgentsBridge().available;
  if (hasKey) return "key";
  return inTheApp ? "plan" : null;
}

function readyWords({ id, name }: DefaultModel): string {
  return isLocalModel(id)
    ? `Ready. Your bots answer you with ${name}, while the desktop app is open on your computer.`
    : `Ready. Your bots answer with ${name}.`;
}
