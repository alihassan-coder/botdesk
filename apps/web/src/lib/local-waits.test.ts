import { describe, expect, it } from "vitest";
import type { LocalTurn } from "@/data/types";
import { addWait, formatWaited, isTurnOpen, notedWait, waitOf, waitedWords, waitingWords, type Requester } from "./local-waits";

const turn = (patch: Partial<LocalTurn> = {}): LocalTurn => ({
  id: "lt1", state: "waiting_limit", waitingReason: "limit", desktopId: "d1", desktopName: "Ali's PC", agent: "claude-code",
  agentName: "Claude Code", model: "sonnet", resumeAt: "2026-12-22T14:01:00Z", ...patch,
});
const YOU: Requester = { isYou: true };
const SARA: Requester = { isYou: false, name: "Sara" };
const words = (t: LocalTurn, now: string | null, more: Partial<Parameters<typeof waitingWords>[1]> = {}) =>
  waitingWords(t, { who: YOU, handle: "writer", now: now === null ? null : Date.parse(now), hasWork: true, timeZone: "UTC", ...more });
const NOON = "2026-12-22T12:00:00Z";

describe("what a local turn waits for", () => {
  it("each state's reason; the queue alone is only a moment", () => {
    expect(waitOf(turn())).toBe("limit");
    expect(waitOf(turn({ waitingReason: "ask" }))).toBe("ask");
    expect(waitOf(turn({ state: "interrupted" }))).toBe("lost");
    expect(waitOf(turn({ state: "queued", waitingReason: "offline" }))).toBe("offline");
    expect(waitOf(turn({ state: "parked", waitingReason: "approval" }))).toBe("approval");
    expect(waitOf(turn({ state: "parked", waitingReason: "teammate" }))).toBe("teammate");
    expect(waitOf(turn({ state: "parked", waitingReason: "call" }))).toBe("call");
    expect(waitOf(turn({ state: "queued", waitingReason: undefined }))).toBeUndefined();
    // Back in the queue after its limit reset, with the old reason still on it: it's about to start.
    expect(waitOf(turn({ state: "queued", waitingReason: "limit" }))).toBeUndefined();
    expect(waitOf(turn({ state: "working" }))).toBeUndefined();
    expect(waitOf(undefined)).toBeUndefined();
  });

  it("a turn that waits is still open", () => {
    expect((["queued", "working", "waiting_limit", "interrupted", "parked"] as const).every(isTurnOpen)).toBe(true);
    expect((["succeeded", "failed", "cancelled", "expired"] as const).some(isTurnOpen)).toBe(false);
  });
});

describe("the waiting line's words", () => {
  it("a limit says when it resets, not the minute after that the turn goes back in the queue", () => {
    expect(words(turn(), NOON)).toEqual({
      title: "Your Claude limit resets at 2:00 PM.", next: "@writer carries on then.", kept: "What it did so far is kept.",
    });
  });

  it("times are the reader's own, and another day is named", () => {
    // 22:30 in London is already tomorrow morning in Karachi.
    const late = turn({ resumeAt: "2026-12-22T22:31:00Z" });
    expect(words(late, NOON, { timeZone: "Europe/London" }).title).toBe("Your Claude limit resets at 10:30 PM.");
    expect(words(late, NOON, { timeZone: "Asia/Karachi" }).title).toBe("Your Claude limit resets tomorrow at 3:30 AM.");
  });

  it("once the reset has passed and nothing has come yet it says so, and later it doesn't pretend it's a matter of moments", () => {
    expect(words(turn(), "2026-12-22T14:00:30Z")).toMatchObject({ title: "Your Claude limit has reset.", next: "@writer carries on in a moment." });
    expect(words(turn(), "2026-12-22T14:25:00Z")).toMatchObject({ title: "Your Claude limit reset at 2:00 PM.", next: "@writer hasn't started again yet." });
    expect(words(turn(), "2026-12-23T08:00:00Z").title).toBe("Your Claude limit reset yesterday at 2:00 PM.");
  });

  it("with no known reset it says that it keeps trying; before the reader's clock is known it promises no time", () => {
    expect(words(turn({ resumeAt: undefined }), NOON)).toMatchObject({ title: "Your Claude limit is reached.", next: "@writer tries again every hour." });
    expect(words(turn(), null)).toMatchObject({ title: "Your Claude limit is reached.", next: "@writer carries on when it resets." });
  });

  it("after three limits it asks the person whose plan it is, and tells anyone else who decides", () => {
    const ask = turn({ waitingReason: "ask" });
    expect(words(ask, NOON)).toMatchObject({ title: "This has used your Claude limit 3 times.", next: "Carry on when it resets at 2:00 PM?" });
    expect(words({ ...ask, limitsUsed: 4 }, NOON).title).toBe("This has used your Claude limit 4 times."); // you said Carry on once
    expect(words(ask, "2026-12-22T15:00:00Z").next).toBe("It has reset. Carry on?");
    expect(words({ ...ask, resumeAt: undefined }, NOON).next).toBe("Carry on when it resets?");
    expect(words(ask, NOON, { who: SARA })).toMatchObject({ title: "This has used Sara's Claude limit 3 times.", next: "Sara decides if @writer carries on." });
  });

  it("a computer that's away: it starts, or carries on if it had begun", () => {
    const away = turn({ state: "queued", waitingReason: "offline", resumeAt: undefined });
    expect(words(away, NOON, { hasWork: false })).toEqual({
      title: "Waiting for Ali's PC.", next: "@writer starts when it's back.", kept: "The request is kept.",
    });
    expect(words(away, NOON)).toMatchObject({ next: "@writer carries on when it's back.", kept: "What it did so far is kept." });
    expect(words(turn({ state: "interrupted" }), NOON, { hasWork: false })).toEqual({
      title: "Ali's PC went quiet.", next: "@writer carries on when it's back.", kept: "What it did so far is kept.",
    });
  });

  it("an answer or a teammate: whose, and who", () => {
    const parked = turn({ state: "parked", waitingReason: "approval" });
    expect(words(parked, NOON)).toMatchObject({ title: "Waiting for your answer.", next: "@writer carries on after that." });
    expect(words(parked, NOON, { who: SARA }).title).toBe("Waiting for Sara's answer.");
    expect(words(parked, NOON, { who: { isYou: false } }).title).toBe("Waiting for an answer.");
    const handed = turn({ state: "parked", waitingReason: "teammate" });
    expect(words(handed, NOON, { teammates: ["researcher"] }).title).toBe("Waiting for @researcher.");
    expect(words(handed, NOON, { teammates: ["researcher", "sales"] }).title).toBe("Waiting for @researcher and @sales.");
    expect(words(handed, NOON).title).toBe("Waiting for its teammates.");
  });

  it("an approved action being done: nobody is asked for anything", () => {
    const doing = turn({ state: "parked", waitingReason: "call" });
    expect(words(doing, NOON)).toMatchObject({ title: "Doing what was approved.", next: "@writer carries on after that." });
    expect(addWait(undefined, doing, 60_000)).toBeUndefined();
  });

  it("with a plan it says how far it got; whose limit it is follows who's reading", () => {
    const plan = [{ step: "Read", done: true }, { step: "Write", done: true }, { step: "Check", done: false }];
    expect(words(turn({ plan }), NOON).kept).toBe("2 of 3 steps done and kept.");
    expect(words(turn(), NOON, { who: SARA }).title).toBe("Sara's Claude limit resets at 2:00 PM.");
    expect(words(turn({ agent: "codex", agentName: "Codex" }), NOON, { who: { isYou: false }, handle: undefined })).toMatchObject({
      title: "The Codex limit resets at 2:00 PM.", next: "The bot carries on then.",
    });
  });
});

describe("what a finished reply says it waited for", () => {
  const MINUTE = 60_000;
  const limit = turn();
  const away = turn({ state: "queued", waitingReason: "offline" });

  it("the time, and for what", () => {
    expect(waitedWords(addWait(undefined, limit, 130 * MINUTE)!, YOU)).toBe("Waited 2 h 10 min for your Claude limit");
    expect(waitedWords(addWait(undefined, away, 45 * MINUTE)!, YOU)).toBe("Waited 45 min for Ali's PC");
  });

  it("several waits are one sentence, with the time of all of them", () => {
    const twice = addWait(addWait(undefined, limit, 60 * MINUTE), turn({ waitingReason: "ask" }), 30 * MINUTE)!;
    expect(waitedWords(twice, YOU)).toBe("Waited 1 h 30 min for your Claude limit");
    const then = addWait(addWait(twice, away, 20 * MINUTE), turn({ state: "interrupted" }), 10 * MINUTE)!;
    expect(waitedWords(then, YOU)).toBe("Waited 2 h for your Claude limit and Ali's PC");
  });

  it("not for your answer or a teammate: their cards say it already", () => {
    expect(notedWait(turn({ state: "parked", waitingReason: "approval" }))).toBeUndefined();
    expect(addWait(undefined, turn({ state: "parked", waitingReason: "teammate" }), 60 * MINUTE)).toBeUndefined();
  });

  it("no time when a wait's start wasn't seen, and nothing at all for less than a minute", () => {
    expect(waitedWords(addWait(addWait(undefined, limit, 60 * MINUTE), limit, undefined)!, YOU)).toBe("Waited for your Claude limit");
    expect(waitedWords(addWait(undefined, away, 40_000)!, YOU)).toBeUndefined();
  });

  it("lengths read like speech", () => {
    expect([59_000, MINUTE, 120 * MINUTE, 26 * 60 * MINUTE, 48 * 60 * MINUTE].map(formatWaited)).toEqual([undefined, "1 min", "2 h", "1 day 2 h", "2 days"]);
  });
});
