import { useState } from "react";
import { RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useWhoseRun } from "@/data/store";
import type { Message } from "@/data/types";

/**
 * Has the bot answer the same message again (or sends your own that wasn't sent), without retyping it. It works
 * with the rights and the AI plan of the person who asked, so for anyone else it's a sentence, not a button.
 */
export function TryAgainButton({ message, label = "Try again", variant }: {
  message: Message; label?: string; variant: "default" | "outline" | "ghost";
}) {
  const [busy, setBusy] = useState(false);
  const whose = useWhoseRun(message);

  async function tryAgain() {
    setBusy(true);
    const result = await actions.tryAgain(message);
    setBusy(false);
    if (!result.ok) toast.error(result.error);
  }

  if (whose) return <p className="text-xs text-pretty text-muted-foreground">{whose} asked for this, so only they can try it again.</p>;
  return (
    <Button size="sm" variant={variant} disabled={busy} onClick={() => void tryAgain()}>
      {busy ? <Spinner /> : <RotateCcw />} {label}
    </Button>
  );
}
