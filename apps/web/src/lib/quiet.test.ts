import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { askEvery, isQuiet, onStirred, QUIET_AFTER_MS, quietDependsOn, stir, WORK_IS_HEARD_WITHIN_MS } from "./quiet";
import "./in-use"; // hears what a person does

describe("a page nobody uses", () => {
  let workerSleeps = true;
  let working = false;

  beforeEach(() => {
    vi.useFakeTimers();
    workerSleeps = true;
    working = false;
    quietDependsOn({ workerSleeps: () => workerSleeps, isWorkGoingOn: () => working });
    stir();
  });
  afterEach(() => vi.useRealTimers());

  it("asks nothing after two minutes, and at once when somebody is back", () => {
    const ask = vi.fn();
    const stop = askEvery(20_000, ask);
    vi.advanceTimersByTime(QUIET_AFTER_MS);
    const before = ask.mock.calls.length;
    expect(before).toBe(5);
    vi.advanceTimersByTime(60 * 60_000);
    expect(ask).toHaveBeenCalledTimes(before);

    window.dispatchEvent(new Event("pointermove"));
    expect(ask).toHaveBeenCalledTimes(before + 1);
    window.dispatchEvent(new Event("pointermove")); // still there: its own rhythm again
    expect(ask).toHaveBeenCalledTimes(before + 1);
    vi.advanceTimersByTime(20_000);
    expect(ask).toHaveBeenCalledTimes(before + 2);

    stop();
    vi.advanceTimersByTime(QUIET_AFTER_MS);
    stir();
    expect(ask).toHaveBeenCalledTimes(before + 2);
  });

  it("goes on asking where the server's worker is always there", () => {
    workerSleeps = false;
    const ask = vi.fn();
    const stop = askEvery(20_000, ask);
    vi.advanceTimersByTime(60 * 60_000);
    expect(isQuiet()).toBe(false);
    expect(ask).toHaveBeenCalledTimes(180);
    stir();
    expect(ask).toHaveBeenCalledTimes(180);
    stop();
  });

  it.each(["pointerdown", "keydown", "wheel", "touchmove", "focus"])("is back with a %s", (sign) => {
    vi.advanceTimersByTime(QUIET_AFTER_MS);
    expect(isQuiet()).toBe(true);
    window.dispatchEvent(new Event(sign));
    expect(isQuiet()).toBe(false);
  });

  it("isn't quiet while a bot works, and for two minutes after it was last heard", () => {
    working = true;
    vi.advanceTimersByTime(10 * 60_000);
    expect(isQuiet()).toBe(false);
    stir(); // its last word
    working = false;
    vi.advanceTimersByTime(QUIET_AFTER_MS - 1);
    expect(isQuiet()).toBe(false);
    vi.advanceTimersByTime(1);
    expect(isQuiet()).toBe(true);
  });

  it("doesn't wait for ever for work it never hears of again", () => {
    working = true;
    vi.advanceTimersByTime(WORK_IS_HEARD_WITHIN_MS);
    expect(isQuiet()).toBe(true);
  });

  it("calls back only whoever heard that it was quiet", () => {
    const tell = vi.fn();
    const stop = onStirred(tell);
    vi.advanceTimersByTime(QUIET_AFTER_MS);
    stir(); // nobody had asked, so nobody stopped
    expect(tell).not.toHaveBeenCalled();
    vi.advanceTimersByTime(QUIET_AFTER_MS);
    expect(isQuiet()).toBe(true);
    stir();
    expect(tell).toHaveBeenCalledTimes(1);
    stop();
  });
});
