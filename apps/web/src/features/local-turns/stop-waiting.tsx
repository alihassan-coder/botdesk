import { Square } from "lucide-react";
import { Spinner } from "@/components/ui/spinner";
import { actions } from "@/data/store";
import { LineButton } from "./line-button";
import { usePressed } from "./use-pressed";

/** Ends the work that waits. What's in the reply already stays. */
export function StopWaiting({ runId, botName }: { runId: string; botName: string }) {
  const [isStopping, stop] = usePressed(actions.stopRun);
  return (
    <LineButton onClick={() => void stop(runId)} disabled={isStopping} aria-label={`Stop ${botName}`}>
      {isStopping ? <Spinner /> : <Square className="fill-current" />} Stop
    </LineButton>
  );
}
