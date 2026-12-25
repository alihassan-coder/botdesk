import { useEffect } from "react";
import { actions, useOwnApiNames, useOwnApis } from "@/data/store";
import type { ToolCallPart } from "@/data/types";
import { ownApiOf } from "@/lib/tool-words";

let asked = false;

/** The names of the apps connected by their API, loaded the first time a chat shows a step in one. */
export function useAppNames(steps: Pick<ToolCallPart, "tool">[]): Record<string, string> {
  const isLoading = useOwnApis().status === "loading";
  const needed = isLoading && steps.some((step) => ownApiOf(step.tool) !== undefined);
  useEffect(() => {
    if (!needed || asked) return;
    asked = true; // a long chat has many steps: one request is enough
    void actions.loadOwnApis().finally(() => (asked = false));
  }, [needed]);
  return useOwnApiNames();
}
