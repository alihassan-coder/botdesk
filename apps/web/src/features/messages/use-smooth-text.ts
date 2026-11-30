import { useEffect, useRef, useState } from "react";
import { prefersReducedMotion } from "@/lib/scroll";
import { arrive, finish, startReveal, step, visibleText, type Reveal } from "@/lib/stream-reveal";

/**
 * A streaming reply's text, revealed at the pace it arrives instead of in the clumps it lands in
 * (see lib/stream-reveal), ending at whole words. When the reply completes mid-reveal, the rest
 * glides in. `revealing`: words are still coming (the reply streams, or its reveal is catching up).
 *
 * A reply that mounts complete shows whole at once; one that mounts streaming reveals from the
 * start. With reduced motion, text shows as it arrives.
 */
export function useSmoothText(text: string, streaming: boolean): { text: string; revealing: boolean } {
  const reduced = prefersReducedMotion();
  const [shown, setShown] = useState(() => (streaming ? 0 : text.length));
  const reveal = useRef<Reveal | null>(null);
  const frame = useRef(0);

  useEffect(() => {
    if (reduced) return;
    const now = performance.now();
    let next = arrive(reveal.current ?? startReveal(streaming ? 0 : text.length), text.length, now);
    if (!streaming) next = finish(next, now);
    reveal.current = next;
    if (next.caughtUp || frame.current) return;
    const tick = () => {
      const moved = step(reveal.current!, performance.now());
      reveal.current = moved;
      setShown(moved.shown);
      frame.current = moved.caughtUp ? 0 : requestAnimationFrame(tick);
    };
    frame.current = requestAnimationFrame(tick);
  }, [text.length, streaming, reduced]);

  // Only on unmount (a new arrival must not stop the frames already running). Forgetting the frame
  // matters: StrictMode mounts again after this, and the effect above must then start a new one.
  useEffect(
    () => () => {
      cancelAnimationFrame(frame.current);
      frame.current = 0;
    },
    [],
  );

  if (reduced) return { text, revealing: streaming };
  return { text: visibleText(text, shown), revealing: streaming || shown < text.length };
}
