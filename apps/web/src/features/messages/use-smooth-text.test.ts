import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSmoothText } from "./use-smooth-text";

const BURST = "Hello there, this is a reply that arrived in one burst.";
const frames = (n: number) =>
  act(() => {
    for (let i = 0; i < n; i++) vi.advanceTimersToNextFrame();
  });

describe("useSmoothText", () => {
  beforeEach(() => vi.useFakeTimers({ toFake: ["requestAnimationFrame", "cancelAnimationFrame", "performance"] }));
  afterEach(() => vi.useRealTimers());

  it("reveals a burst of words over the next frames, word by word, and catches up", () => {
    const { result, rerender } = renderHook(({ text }) => useSmoothText(text, true), { initialProps: { text: "" } });
    rerender({ text: BURST });
    frames(4);
    const partway = result.current.text;
    expect(partway.length).toBeGreaterThan(0);
    expect(partway.length).toBeLessThan(BURST.length);
    expect(BURST.startsWith(partway) && /(\w|[.,])$/.test(partway)).toBe(true); // a whole word, never half of one
    frames(60);
    expect(result.current).toEqual({ text: BURST, revealing: true }); // still streaming
  });

  it("when the reply completes mid-reveal, the rest glides in over a few frames instead of popping", () => {
    const { result, rerender } = renderHook(({ text, streaming }) => useSmoothText(text, streaming), { initialProps: { text: "", streaming: true } });
    rerender({ text: BURST, streaming: true });
    frames(2);
    rerender({ text: BURST, streaming: false });
    expect(result.current.text.length).toBeLessThan(BURST.length);
    frames(20);
    expect(result.current).toEqual({ text: BURST, revealing: false });
  });

  it("still reveals under StrictMode, where effects mount, unmount and mount again", () => {
    // Mounted with words already in it: a reply's first words replace its typing stand-in.
    const { result } = renderHook(() => useSmoothText(BURST, true), { reactStrictMode: true });
    frames(60);
    expect(result.current.text).toBe(BURST);
  });

  it("shows a complete reply whole, at once", () => {
    const { result } = renderHook(() => useSmoothText("All of it", false));
    expect(result.current).toEqual({ text: "All of it", revealing: false });
  });
});
