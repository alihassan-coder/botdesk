import { useEffect, useEffectEvent, useState } from "react";

/** Long enough for a chat that just opened to settle, and for the empty region to be noticed first. */
const SAY_AFTER_MS = 600;
const FORGET_AFTER_MS = 6_000;

/**
 * Tells a screen reader `text` once for each `about`, however often `text` changes with the clock. The
 * words leave again afterwards, so someone reading through the page doesn't meet them twice.
 */
export function SaidOnce({ about, text }: { about: string; text: string }) {
  const [said, setSaid] = useState("");
  const say = useEffectEvent(() => setSaid(text));

  useEffect(() => {
    const saying = setTimeout(() => say(), SAY_AFTER_MS);
    const forgetting = setTimeout(() => setSaid(""), FORGET_AFTER_MS);
    return () => {
      clearTimeout(saying);
      clearTimeout(forgetting);
    };
  }, [about]);

  return (
    <p role="status" className="sr-only">
      {said}
    </p>
  );
}
