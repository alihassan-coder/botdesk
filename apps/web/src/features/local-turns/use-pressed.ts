import { useState } from "react";
import { toast } from "sonner";
import type { ActionResult } from "@/data/store";

/**
 * A button on the waiting line: it stays pressed after the server said yes, because the line itself
 * only goes when the work moves on, a moment later. A refusal gives it back and says why.
 */
export function usePressed<Args extends unknown[]>(action: (...args: Args) => Promise<ActionResult>) {
  const [isPressed, setIsPressed] = useState(false);

  async function press(...args: Args) {
    setIsPressed(true);
    const result = await action(...args);
    if (result.ok) return;
    setIsPressed(false);
    toast.error(result.error);
  }

  return [isPressed, press] as const;
}
