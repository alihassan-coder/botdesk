import { useEffect, useState } from "react";
import { CirclePause } from "lucide-react";
import { actions, useIsWaitingToStart } from "@/data/store";
import { askEvery } from "@/lib/quiet";
import { WakingLine } from "./waking-line";

/**
 * A reply normally starts within a second, after the one being written, or once the server's worker is up.
 * Waiting this long, we ask the server why.
 */
const FIRST_CHECK_MS = 20_000;
const NEXT_CHECK_MS = 60_000;

/**
 * Your message is saved but no bot can start on it, because the server's worker has stopped. Without
 * this the chat would only look slow. It goes away by itself once a worker is back.
 */
export function PausedNotice({ threadId }: { threadId: string }) {
  // Remounted for each wait, so an old answer never shows on a new message.
  return useIsWaitingToStart(threadId) ? <WaitingToStart key={threadId} threadId={threadId} /> : null;
}

function WaitingToStart({ threadId }: { threadId: string }) {
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    let left = false;
    let stop = () => {};
    async function check() {
      const answer = await actions.areBotsPaused();
      if (!left) setPaused(answer);
    }
    const first = setTimeout(() => {
      void check();
      stop = askEvery(NEXT_CHECK_MS, () => void check());
    }, FIRST_CHECK_MS);
    return () => {
      left = true;
      clearTimeout(first);
      stop();
    };
  }, []);

  if (!paused) return <WakingLine threadId={threadId} />;
  return (
    <div role="status" className="flex w-full max-w-[560px] items-center gap-3 rounded-2xl border border-dashed px-3.5 py-2.5 text-[13px]">
      <CirclePause className="size-4 shrink-0 text-muted-foreground" aria-hidden />
      <p className="min-w-0 flex-1">
        <span className="font-medium">Bots are paused right now</span>
        <span className="block text-xs text-muted-foreground">
          Your message is saved. The reply starts by itself when they&apos;re back.
        </span>
      </p>
    </div>
  );
}
