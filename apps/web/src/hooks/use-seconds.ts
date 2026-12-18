import { useSyncExternalStore } from "react";

/*
 * A clock that ticks every second, for the few labels that count up live ("Working… · 1:12").
 * Shared by everything on the page that shows one, and stopped when nothing does. Like useNow,
 * it's null on the server and during hydration, so server and browser HTML match.
 */

const listeners = new Set<() => void>();
let current: number | null = null;
let timer: ReturnType<typeof setInterval> | undefined;

function subscribe(onTick: () => void) {
  listeners.add(onTick);
  timer ??= setInterval(() => {
    current = Date.now();
    listeners.forEach((listener) => listener());
  }, 1_000);
  return () => {
    listeners.delete(onTick);
    if (listeners.size > 0) return;
    clearInterval(timer);
    timer = undefined;
    current = null;
  };
}

function getSnapshot() {
  current ??= Date.now();
  return current;
}

/** The current time in ms, every second. `null` on the server. */
export function useSeconds(): number | null {
  return useSyncExternalStore(subscribe, getSnapshot, () => null);
}
