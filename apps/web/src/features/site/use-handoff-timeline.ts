import { useCallback, useEffect, useState, type RefObject } from "react";
import { useReducedMotion } from "./use-reduced-motion";

/*
 * The hand-off scene's clock. It plays once, in under 5 seconds, when the scene is half in
 * view and the tab is visible; then it stops and waits for you. Steps:
 *   0 your message   1 it travels to Chief   2 Chief thinks   3 Chief hands out three tasks
 *   4 the teammates work   5 two are done   6 the third teammate asks for your approval (the last frame)
 * With reduced motion the scene is the last frame from the start. While `paused` (the scene is
 * changing job) the clock waits, and starts from the top once the new job is in place.
 */
export const FINAL_STEP = 6;
const STEPS: [ms: number, step: number][] = [
  [350, 1],
  [900, 2],
  [1700, 3],
  [2350, 4],
  [3300, 5],
  [3900, 6],
];

export type Decision = "approved" | "denied" | null;

export function useHandoffTimeline(stage: RefObject<HTMLElement | null>, paused = false) {
  const reduced = useReducedMotion();
  const [played, setPlayed] = useState(0);
  const [decision, setDecision] = useState<Decision>(null);
  /** Bumped by Replay, so the clock starts again. */
  const [run, setRun] = useState(0);

  useEffect(() => {
    const el = stage.current;
    if (reduced || paused || !el) return;
    const timers: number[] = [];
    let started = false;
    let inView = false;
    const start = () => {
      if (started) return;
      started = true;
      for (const [ms, step] of STEPS) timers.push(window.setTimeout(() => setPlayed(step), ms));
    };
    const startWhenSeen = () => {
      if (inView && document.visibilityState === "visible") start();
    };
    // Where the browser can't tell what's on screen, play straight away.
    if (typeof IntersectionObserver !== "function") {
      start();
      return () => timers.forEach(clearTimeout);
    }
    // Half of it in view, or half the screen filled with it (a tall scene on a short screen).
    const observer = new IntersectionObserver(
      ([entry]) => {
        inView = entry.intersectionRatio >= 0.5 || entry.intersectionRect.height >= window.innerHeight * 0.5;
        startWhenSeen();
      },
      { threshold: [0, 0.25, 0.5, 0.75, 1] },
    );
    observer.observe(el);
    document.addEventListener("visibilitychange", startWhenSeen);
    return () => {
      observer.disconnect();
      document.removeEventListener("visibilitychange", startWhenSeen);
      timers.forEach(clearTimeout);
    };
  }, [reduced, paused, run, stage]);

  const replay = useCallback(() => {
    setDecision(null);
    setPlayed(0);
    setRun((n) => n + 1);
  }, []);

  return {
    step: reduced ? FINAL_STEP : played,
    decision,
    decide: setDecision,
    replay,
    reduced,
  };
}
