import { describe, expect, it } from "vitest";
import { arrive, finish, startReveal, step, visibleText, type Reveal } from "./stream-reveal";

const FRAME = 16;

/** Plays arrivals ([at ms, total length]) and frames every 16 ms until `until`; the shown length after each frame. */
function play(arrivals: [number, number][], until: number, { finishAt }: { finishAt?: number } = {}) {
  let reveal: Reveal = startReveal(0);
  const pending = [...arrivals];
  const shown: { at: number; shown: number; target: number }[] = [];
  for (let at = 0; at <= until; at += FRAME) {
    while (pending.length && pending[0][0] <= at) reveal = arrive(reveal, pending.shift()![1], at);
    if (finishAt !== undefined && at === finishAt) reveal = finish(reveal, at);
    reveal = step(reveal, at);
    shown.push({ at, shown: reveal.shown, target: reveal.target });
  }
  return shown;
}

describe("the reveal of a streaming reply", () => {
  it("flows evenly while text arrives in clumps: no standing still between them, no rushing", () => {
    // 150 characters every half second, as a slow database or a chunky provider sends them.
    const frames = play([[0, 150], [500, 300], [1000, 450], [1500, 600], [2000, 750]], 2000);
    const flowing = frames.filter((f) => f.at > 500 && f.at <= 2000);
    const steps = flowing.slice(1).map((f, i) => f.shown - flowing[i].shown);
    expect(Math.min(...steps)).toBeGreaterThan(0); // every frame moves
    expect(Math.max(...steps)).toBeLessThanOrEqual(3 * (150 / (500 / FRAME))); // about the arrival pace, never a burst
  });

  it("never shows more than has arrived", () => {
    const frames = play([[0, 40], [100, 41], [700, 400]], 1500);
    expect(frames.every((f) => f.shown <= f.target)).toBe(true);
  });

  it("once the reply is complete, the rest glides in within a third of a second instead of popping in", () => {
    const frames = play([[0, 100], [600, 900]], 1200, { finishAt: 608 });
    const after = frames.filter((f) => f.at >= 608);
    const caughtUp = after.find((f) => f.shown === 900);
    expect(caughtUp!.at - 608).toBeLessThanOrEqual(340);
    const steps = after.slice(1).map((f, i) => f.shown - after[i].shown);
    expect(Math.max(...steps)).toBeLessThan(900 / 4); // spread over frames, not one jump
  });

  it("what was already there when it started shows at once", () => {
    expect(startReveal(120).shown).toBe(120);
  });

  it("text that got shorter (replaced by the saved reply) is followed at once", () => {
    let reveal = arrive(startReveal(200), 120, 0);
    reveal = step(reveal, 16);
    expect(reveal.shown).toBe(120);
  });

  it("is caught up and asks for no more frames once everything is shown", () => {
    let reveal = arrive(startReveal(0), 30, 0);
    reveal = finish(reveal, 0);
    for (let at = 0; at < 1000; at += FRAME) reveal = step(reveal, at);
    expect(reveal).toMatchObject({ shown: 30, target: 30, caughtUp: true });
  });
});

describe("visibleText", () => {
  it("ends at a whole word while revealing, so words never show half-typed", () => {
    expect(visibleText("Hello brave new world", 9)).toBe("Hello");
    expect(visibleText("Hello brave new world", 12)).toBe("Hello brave");
  });

  it("shows everything once caught up, and cuts a very long word (a URL, a code line) where it is", () => {
    expect(visibleText("Hello brave new world", 21)).toBe("Hello brave new world");
    const url = "See https://example.com/a/very/long/path/that/keeps/going";
    expect(visibleText(url, 40)).toBe(url.slice(0, 40));
  });
});
