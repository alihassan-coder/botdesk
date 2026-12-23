import { act, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderUI } from "@/test/render";
import { CheckIn } from "./check-in";
import { INBOX_RECEIPT } from "./job-story";

const LINE = "Checked by GPT · 1 confirmed · 1 not confirmed";

/** Puts the receipt at this height on the screen, and lets the test say when it's scrolled to. */
function placeAt(top: number) {
  let see: IntersectionObserverCallback = () => {};
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({ top } as DOMRect);
  vi.stubGlobal("IntersectionObserver", class {
    constructor(callback: IntersectionObserverCallback) { see = callback; }
    observe() {}
    disconnect() {}
  });
  return () => act(() => see([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver));
}

const waits = () => screen.getByText(LINE).closest("[data-waiting]") !== null;

describe("CheckIn", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("holds a receipt back while it's below the screen, until it's scrolled to", () => {
    const scrollTo = placeAt(5000);
    renderUI(<CheckIn receipt={INBOX_RECEIPT} arriving paper />);
    expect(waits()).toBe(true);
    scrollTo();
    expect(waits()).toBe(false);
  });

  it("never holds back one that's on the screen already", () => {
    placeAt(100);
    renderUI(<CheckIn receipt={INBOX_RECEIPT} arriving paper />);
    expect(waits()).toBe(false);
  });
});
