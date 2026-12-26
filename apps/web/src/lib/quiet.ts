/*
 * When does this page stop asking the server things by itself (ADR 0061)? Only where the server sleeps while
 * nobody needs it (`workerSleeps`), and there once nobody has touched the page for two minutes and no bot has worked
 * where it looks. Every question keeps the server and its database awake, and those hours are counted. Whatever a
 * person does brings it all back at once: a touch, a key, coming back to the tab or the window, opening a chat,
 * sending a message, a notification that arrives. On every other server a page is never quiet.
 */
export const QUIET_AFTER_MS = 2 * 60_000;
/** Work we haven't heard anything from for this long is over, or stuck: no tool may take longer. */
export const WORK_IS_HEARD_WITHIN_MS = 20 * 60_000;

let stirredAt = Date.now(); // opening the page is using it
let store = { workerSleeps: () => false, isWorkGoingOn: () => false };
let somebodyWasTold = false;
const whenStirred = new Set<() => void>();

/** Whether to leave the server alone. Whoever asks and hears yes is called back when it's over (`onStirred`). */
export function isQuiet(): boolean {
  const silence = Date.now() - stirredAt;
  const quiet = store.workerSleeps() && silence >= QUIET_AFTER_MS && (silence >= WORK_IS_HEARD_WITHIN_MS || !store.isWorkGoingOn());
  somebodyWasTold ||= quiet;
  return quiet;
}

/** Something happened: a person did something, a bot was heard, a notification came. */
export function stir(): void {
  stirredAt = Date.now();
  if (!somebodyWasTold) return;
  somebodyWasTold = false;
  for (const tell of [...whenStirred]) tell();
}

/** Calls back each time the page was quiet and isn't any more. Returns how to stop. */
export function onStirred(tell: () => void): () => void {
  whenStirred.add(tell);
  return () => void whenStirred.delete(tell);
}

/** Asks every `ms`, not while the page is quiet, and at once when that's over. Returns how to stop. */
export function askEvery(ms: number, ask: () => void): () => void {
  const timer = setInterval(() => {
    if (!isQuiet()) ask();
  }, ms);
  const stop = onStirred(ask);
  return () => {
    clearInterval(timer);
    stop();
  };
}

/** The store knows whether the server sleeps, and whether a bot is at work where this page looks. */
export function quietDependsOn(knows: typeof store): void {
  store = knows;
}

if (typeof window !== "undefined") window.addEventListener("focus", stir);
