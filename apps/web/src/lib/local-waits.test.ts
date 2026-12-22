import { describe, expect, it } from "vitest";
import type { LocalTurn } from "@/data/types";
import { addWait, formatWaited, isTurnOpen, waitOf, waitedWords, waitingWords } from "./local-waits";

const turn = (patch: Partial<LocalTurn> = {}): LocalTurn => ({
  id: "lt1", state: "waiting_limit", waitingReason: "limit", desktopId: "d1", desktopName: "Ali's PC", agent: "claude-code",
  agentName: "Claude Code", model: "sonnet", resumeAt: "2026-12-22T14:01:00Z", ...patch,
});
const at = (iso: string) => Date.parse(iso);
const words = (t: LocalTurn, now: string | null, more: Partial<Parameters<typeof waitingWords>[1]> = {}) =>
  waitingWords(t, { whose: "your", handle: "writer", now: now === null ? null : at(now), hasWork: true, timeZone: "UTC", ...more });

describe("what a local turn waits for", () => {
  it("waits for a limit, a computer that's away, or one that went quiet; the queue alone is only a moment", () => {
    expect(waitOf(turn())).toBe("limit");
    expect(waitOf(turn({ state: "interrupted" }))).toBe("lost");
    expect(waitOf(turn({ state: "queued", waitingReason: "offline" }))).toBe("offline");
    expect(waitOf(turn({ state: "queued", waitingReason: undefined }))).toBeUndefined();
    // Back in the queue after its limit reset, with the old reason still on it: it's about to start.
    expect(waitOf(turn({ state: "queued", waitingReason: "limit" }))).toBeUndefined();
    expect(waitOf(turn({ state: "working" }))).toBeUndefined();
    expect(waitOf(undefined)).toBeUndefined();
  });

  it("a turn that waits is still open", () => {
    expect((["queued", "working", "waiting_limit", "interrupted"] as const).every(isTurnOpen)).toBe(true);
    expect((["succeeded", "failed", "cancelled", "expired"] as const).some(isTurnOpen)).toBe(false);
  });
});

describe("the waiting line's words", () => {
  it("a limit says when it resets, not the minute after that the turn goes back in the queue", () => {
    expect(words(turn(), "2026-12-22T11:30:00Z")).toEqual({
      title: "Your Claude limit resets at 2:00 PM.", next: "@writer carries on then.", kept: "What it did so far is kept.",
    });
  });

  it("another day is named: tomorrow, a weekday within the week, else the date", () => {
    expect(words(turn({ resumeAt: "2026-12-23T09:01:00Z" }), "2026-12-22T22:00:00Z").title).toBe("Your Claude limit resets tomorrow at 9:00 AM.");
    expect(words(turn({ resumeAt: "2026-12-25T09:01:00Z" }), "2026-12-22T22:00:00Z").title).toBe("Your Claude limit resets on Friday at 9:00 AM.");
    expect(words(turn({ resumeAt: "2027-01-04T09:01:00Z" }), "2026-12-22T22:00:00Z").title).toBe("Your Claude limit resets on January 4 at 9:00 AM.");
  });

  it("times are the reader's own", () => {
    // 22:30 in London is already tomorrow morning in Karachi.
    const resumeAt = "2026-12-22T22:31:00Z";
    expect(words(turn({ resumeAt }), "2026-12-22T18:00:00Z", { timeZone: "Europe/London" }).title).toBe("Your Claude limit resets at 10:30 PM.");
    expect(words(turn({ resumeAt }), "2026-12-22T18:00:00Z", { timeZone: "Asia/Karachi" }).title).toBe("Your Claude limit resets tomorrow at 3:30 AM.");
  });

  it("once the reset has passed and nothing has come yet it says so, and later it doesn't pretend it's a matter of moments", () => {
    expect(words(turn(), "2026-12-22T14:00:30Z")).toMatchObject({ title: "Your Claude limit has reset.", next: "@writer carries on in a moment." });
    expect(words(turn(), "2026-12-22T14:25:00Z")).toMatchObject({ title: "Your Claude limit reset at 2:00 PM.", next: "@writer hasn't started again yet." });
    expect(words(turn(), "2026-12-23T08:00:00Z").title).toBe("Your Claude limit reset yesterday at 2:00 PM.");
  });

  it("with no known reset it says that it keeps trying", () => {
    expect(words(turn({ resumeAt: undefined }), "2026-12-22T11:30:00Z")).toMatchObject({
      title: "Your Claude limit is reached.", next: "@writer tries again every hour.",
    });
  });

  it("before the reader's clock is known it promises no time", () => {
    expect(words(turn(), null)).toMatchObject({ title: "Your Claude limit is reached.", next: "@writer carries on when it resets." });
  });

  it("a computer that's away: it starts, or carries on if it had begun", () => {
    const away = turn({ state: "queued", waitingReason: "offline", resumeAt: undefined });
    expect(words(away, "2026-12-22T11:30:00Z", { hasWork: false })).toEqual({
      title: "Waiting for Ali's PC.", next: "@writer starts when it's back.", kept: "The request is kept.",
    });
    expect(words(away, "2026-12-22T11:30:00Z")).toMatchObject({ next: "@writer carries on when it's back.", kept: "What it did so far is kept." });
    expect(words(turn({ state: "interrupted" }), "2026-12-22T11:30:00Z", { hasWork: false })).toEqual({
      title: "Ali's PC went quiet.", next: "@writer carries on when it's back.", kept: "What it did so far is kept.",
    });
  });

  it("with a plan it says how far it got; whose limit it is follows who's reading", () => {
    const plan = [{ step: "Read", done: true }, { step: "Write", done: true }, { step: "Check", done: false }];
    expect(words(turn({ plan }), "2026-12-22T11:30:00Z").kept).toBe("2 of 3 steps done and kept.");
    expect(words(turn(), "2026-12-22T11:30:00Z", { whose: "Sara's" }).title).toBe("Sara's Claude limit resets at 2:00 PM.");
    expect(words(turn({ agent: "codex", agentName: "Codex" }), "2026-12-22T11:30:00Z", { whose: undefined, handle: undefined })).toMatchObject({
      title: "The Codex limit resets at 2:00 PM.", next: "The bot carries on then.",
    });
  });
});

describe("what a finished reply says it waited for", () => {
  const MINUTE = 60_000;

  it("the time, and for what", () => {
    expect(waitedWords(addWait(undefined, "limit", turn(), 130 * MINUTE), "your")).toBe("Waited 2 h 10 min for your Claude limit");
    expect(waitedWords(addWait(undefined, "offline", turn(), 45 * MINUTE), "your")).toBe("Waited 45 min for Ali's PC");
  });

  it("several waits are one sentence, with the time of all of them", () => {
    const twice = addWait(addWait(undefined, "limit", turn(), 60 * MINUTE), "limit", turn(), 30 * MINUTE);
    expect(waitedWords(twice, "your")).toBe("Waited 1 h 30 min for your Claude limit");
    const then = addWait(addWait(twice, "offline", turn(), 20 * MINUTE), "lost", turn(), 10 * MINUTE);
    expect(waitedWords(then, "your")).toBe("Waited 2 h for your Claude limit and Ali's PC");
  });

  it("no time when a wait's start wasn't seen, and nothing at all for less than a minute", () => {
    expect(waitedWords(addWait(addWait(undefined, "limit", turn(), 60 * MINUTE), "limit", turn(), undefined), "your")).toBe("Waited for your Claude limit");
    expect(waitedWords(addWait(undefined, "lost", turn(), 40_000), "your")).toBeUndefined();
  });

  it("lengths read like speech", () => {
    expect([59_000, MINUTE, 120 * MINUTE, 26 * 60 * MINUTE, 48 * 60 * MINUTE].map(formatWaited)).toEqual([undefined, "1 min", "2 h", "1 day 2 h", "2 days"]);
  });
});
