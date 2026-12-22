import { Hourglass } from "lucide-react";
import { useRequester } from "@/data/store";
import type { ReplyWait } from "@/data/types";
import { waitedWords } from "@/lib/local-waits";

/** Under a finished reply that had to wait (ADR 0040): "Waited 2 h 10 min for your Claude limit". */
export function WaitedNote({ waited, threadId }: { waited: ReplyWait; threadId: string }) {
  const { whose } = useRequester({ threadId, requesterId: waited.requesterId });
  const words = waitedWords(waited, whose);
  if (!words) return null;
  return (
    <p className="-mt-1 flex items-center gap-1 text-xs text-muted-foreground">
      <Hourglass aria-hidden className="size-3 shrink-0" /> {words}
    </p>
  );
}
