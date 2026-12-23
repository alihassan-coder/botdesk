import { Spinner } from "@/components/ui/spinner";
import { actions } from "@/data/store";
import { LineButton } from "./line-button";
import { usePressed } from "./use-pressed";

/** Yes to "Carry on when it resets?": the work may take the next window of your plan too. */
export function CarryOn({ runId }: { runId: string }) {
  const [isSaying, carryOn] = usePressed(actions.carryOnLocalTurn);
  return (
    <LineButton variant="default" onClick={() => void carryOn(runId)} disabled={isSaying}>
      {isSaying && <Spinner />} Carry on
    </LineButton>
  );
}
