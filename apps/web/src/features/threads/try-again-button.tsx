import { useState } from "react";
import { RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions } from "@/data/store";
import type { Message } from "@/data/types";

/** Has the bot answer the same message again (or sends your own that wasn't sent), without retyping it. */
export function TryAgainButton({ message, label = "Try again", variant }: {
  message: Message; label?: string; variant: "default" | "outline" | "ghost";
}) {
  const [busy, setBusy] = useState(false);

  async function tryAgain() {
    setBusy(true);
    const result = await actions.tryAgain(message);
    setBusy(false);
    if (!result.ok) toast.error(result.error);
  }

  return (
    <Button size="sm" variant={variant} disabled={busy} onClick={() => void tryAgain()}>
      {busy ? <Spinner /> : <RotateCcw />} {label}
    </Button>
  );
}
