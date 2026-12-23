import { useEffect } from "react";
import { actions, useDesktops } from "@/data/store";
import type { Desktop } from "@/data/types";

const LOOK_AGAIN_MS = 2_500;

/**
 * The always-on computer that was linked since there were only the ones in `before`; null until then, and
 * while `before` is null. It looks again every moment until that computer has also said which tools it has.
 */
export function useNewComputer(before: readonly string[] | null): Desktop | null {
  const { items } = useDesktops();
  const found = (before && items.find((d) => d.alwaysOn && !before.includes(d.id))) || null;
  const complete = found !== null && found.agents.length > 0;
  const looking = before !== null && !complete;

  useEffect(() => {
    if (!looking) return;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void actions.loadDesktops({ force: true });
    }, LOOK_AGAIN_MS);
    return () => clearInterval(timer);
  }, [looking]);

  // Its tools' models are ones to pick from now on.
  useEffect(() => {
    if (complete) void actions.loadModels({ refresh: true });
  }, [complete]);

  return found;
}
