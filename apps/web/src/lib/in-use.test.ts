import { fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { isInUse, noteUse, onBackInUse, USED_WITHIN_MS } from "./in-use";

beforeEach(() => {
  vi.useFakeTimers();
  noteUse();
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("a page nobody touched for a minute isn't in use, until the next move", () => {
  const back = vi.fn();
  const stop = onBackInUse(back);
  vi.advanceTimersByTime(USED_WITHIN_MS - 1);
  expect(isInUse()).toBe(true);
  fireEvent.keyDown(window);
  expect(back).not.toHaveBeenCalled(); // never left

  vi.advanceTimersByTime(USED_WITHIN_MS);
  expect(isInUse()).toBe(false);
  fireEvent.pointerMove(window);
  expect(isInUse()).toBe(true);
  expect(back).toHaveBeenCalledTimes(1);

  stop();
  vi.advanceTimersByTime(USED_WITHIN_MS);
  fireEvent.pointerMove(window);
  expect(back).toHaveBeenCalledTimes(1);
});

it("a tab opened in the background is come back to the first time it's in view", () => {
  const back = vi.fn();
  const stop = onBackInUse(back);
  fireEvent(document, new Event("visibilitychange"));
  expect(back).toHaveBeenCalledTimes(1);
  stop();
});

it("another tab in front means it isn't, and coming back means it is", () => {
  const back = vi.fn();
  const stop = onBackInUse(back);
  const visible = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  fireEvent(document, new Event("visibilitychange"));
  expect(isInUse()).toBe(false);
  visible.mockReturnValue("visible");
  fireEvent(document, new Event("visibilitychange"));
  expect(isInUse()).toBe(true);
  expect(back).toHaveBeenCalledTimes(1);
  stop();
});
