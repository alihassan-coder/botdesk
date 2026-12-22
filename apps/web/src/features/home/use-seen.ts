import { useEffect, type RefObject } from "react";

/** How long something has to be on screen, in a tab you're looking at, before it counts as seen. */
export const SEEN_AFTER_MS = 3_000;

/**
 * Calls `onSeen` once `ref` has been on screen for a few seconds in a visible tab. Home draws both its
 * phone and its big-screen version and hides one with CSS: the hidden one never counts as on screen.
 * `what` names what's shown, so something new in the same place is seen again; null while there's nothing.
 */
export function useSeen(ref: RefObject<HTMLElement | null>, what: string | null, onSeen: () => void) {
  useEffect(() => {
    const element = ref.current;
    if (what === null || !element || typeof IntersectionObserver === "undefined") return;
    let onScreen = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const update = () => {
      clearTimeout(timer);
      if (onScreen && document.visibilityState === "visible") timer = setTimeout(onSeen, SEEN_AFTER_MS);
    };
    const observer = new IntersectionObserver((entries) => {
      onScreen = entries.at(-1)?.isIntersecting ?? false;
      update();
    });
    observer.observe(element);
    document.addEventListener("visibilitychange", update);
    return () => {
      clearTimeout(timer);
      observer.disconnect();
      document.removeEventListener("visibilitychange", update);
    };
  }, [ref, what, onSeen]);
}
