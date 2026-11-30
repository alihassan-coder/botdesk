/**
 * How a streaming reply's text is revealed. Text reaches the page in clumps (a provider's
 * chunks, joined while each is saved), so showing it as it lands looks like stop-and-go. Instead
 * each clump is spread over the time the next one is expected in (the last gap between them),
 * plus a little, so the text keeps moving at about the pace it arrives and never runs dry while
 * the next clump is on its way. Once the reply is complete, the rest glides in quickly.
 *
 * Pure: the caller passes the time (requestAnimationFrame's) and draws `shown` characters.
 */

export interface Reveal {
  /** Characters shown so far (fractional: it moves a little every frame). */
  shown: number;
  /** Characters that have arrived. */
  target: number;
  /** Characters per millisecond, until the next arrival sets it again. */
  speed: number;
  /** The expected time between arrivals, in ms. */
  gap: number;
  /** Whether `gap` was measured (two arrivals seen) or is still the first guess. */
  paced: boolean;
  lastArrival?: number;
  lastFrame?: number;
  finished: boolean;
  /** Everything that arrived is shown: no more frames needed until something new arrives. */
  caughtUp: boolean;
}

/** Before two arrivals tell us the pace. */
const FIRST_GAP_MS = 250;
const MIN_GAP_MS = 40;
const MAX_GAP_MS = 1000;
/** Spread each clump a bit longer than the gap, so the text is still moving when the next one lands. */
const SPREAD = 1.25;
/** Once complete, what's left takes at most this long. */
const FINISH_MS = 200;
/** Never slower than this (characters per ms), so a short tail doesn't crawl. */
const MIN_SPEED = 0.03;
/** A frame that came late (a busy main thread, a hidden tab) moves at most this much time. */
const MAX_FRAME_MS = 64;

const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

/** A reply that already has `length` characters: those show at once; only what arrives next is revealed. */
export function startReveal(length: number): Reveal {
  return { shown: length, target: length, speed: MIN_SPEED, gap: FIRST_GAP_MS, paced: false, finished: false, caughtUp: true };
}

/** The reply now has `length` characters (more arrived, or it was replaced by its saved text). */
export function arrive(reveal: Reveal, length: number, now: number): Reveal {
  if (length === reveal.target) return reveal;
  if (length < reveal.shown) return { ...reveal, shown: length, target: length, caughtUp: true, lastArrival: now };
  const interval = reveal.lastArrival === undefined ? undefined : now - reveal.lastArrival;
  // The first interval is all we know; after that, lean on the newest but smooth out jitter.
  const gap = interval === undefined ? reveal.gap : clamp(reveal.paced ? (reveal.gap + interval) / 2 : interval, MIN_GAP_MS, MAX_GAP_MS);
  const backlog = length - reveal.shown;
  const speed = Math.max(MIN_SPEED, backlog / (gap * SPREAD), reveal.finished ? backlog / FINISH_MS : 0);
  return { ...reveal, target: length, gap, paced: reveal.paced || interval !== undefined, speed, lastArrival: now, caughtUp: false };
}

/** The reply is complete: what's left glides in now. */
export function finish(reveal: Reveal, now: number): Reveal {
  if (reveal.finished) return reveal;
  const backlog = reveal.target - reveal.shown;
  return { ...reveal, finished: true, speed: Math.max(reveal.speed, backlog / FINISH_MS), lastFrame: reveal.lastFrame ?? now };
}

/** One animation frame at `now`. */
export function step(reveal: Reveal, now: number): Reveal {
  const elapsed = reveal.lastFrame === undefined ? 0 : clamp(now - reveal.lastFrame, 0, MAX_FRAME_MS);
  const shown = Math.min(reveal.target, reveal.shown + reveal.speed * elapsed);
  return { ...reveal, shown, lastFrame: now, caughtUp: shown >= reveal.target };
}

/** A word longer than this (a URL, a line of code) is cut where the reveal is, rather than held back whole. */
const LONGEST_HELD_WORD = 24;

/** The first `shown` characters of `text`, ending at a whole word while the reveal is still going. */
export function visibleText(text: string, shown: number): string {
  if (shown >= text.length) return text;
  const cut = Math.floor(shown);
  const wordEnd = text.slice(0, cut + 1).search(/\s\S*$/);
  return wordEnd >= 0 && cut - wordEnd <= LONGEST_HELD_WORD ? text.slice(0, wordEnd) : text.slice(0, cut);
}
