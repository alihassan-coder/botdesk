import { useWorkRound } from "@/data/store";

/**
 * Under a reply whose bot reached its limit with work left and goes on by itself (ADR 0054). Nothing to press:
 * the Stop button is where it always is.
 */
export function RoundNote({ messageId }: { messageId: string }) {
  const round = useWorkRound(messageId);
  if (!round) return null;
  return (
    <p role="status" className="text-xs text-muted-foreground">
      Still working: round {round.number} of {round.of}
    </p>
  );
}
