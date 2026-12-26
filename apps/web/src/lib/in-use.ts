/*
 * Is someone using this page now? It has to be in view, with a click, key, scroll or touch in the last minute:
 * a screen left open on a desk isn't someone reading it. What counts as read, and whether your phone stays
 * quiet (ADR 0048), both ask here, so they can't disagree.
 */
import { stir } from "./quiet";

export const USED_WITHIN_MS = 60_000;

const SIGNS = ["pointerdown", "pointermove", "keydown", "wheel", "touchmove"] as const;

let usedAt = Date.now(); // opening the page is using it
let lookedAway = false;
const whenBack = new Set<() => void>();

const inView = () => document.visibilityState === "visible";

export const isInUse = () => inView() && !lookedAway && Date.now() - usedAt < USED_WITHIN_MS;

/** Something they did: here on their own, or by opening a chat. */
export function noteUse(): void {
  if (!inView()) return;
  const wasGone = !isInUse();
  lookedAway = false;
  usedAt = Date.now();
  stir();
  if (wasGone) for (const tell of [...whenBack]) tell();
}

/** Calls back each time someone comes back to the page after a minute of nothing, or from another tab. */
export function onBackInUse(tell: () => void): () => void {
  whenBack.add(tell);
  return () => void whenBack.delete(tell);
}

if (typeof window !== "undefined") {
  for (const sign of SIGNS) window.addEventListener(sign, noteUse, { passive: true });
  document.addEventListener("visibilitychange", () => {
    lookedAway = true; // also when it comes into view: a tab opened in the background never said it left
    noteUse();
  });
}
