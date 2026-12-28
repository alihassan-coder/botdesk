import { describe, expect, it } from "vitest";
import type { Lesson } from "@/data/types";
import { correctionsLine, lessonOutcome, roomLines, staysBeside, takesPlaceOf, whatHappened, whatPuttingBackDoes, yesTo } from "./lesson-text";

const lesson = (patch: Partial<Lesson> = {}): Lesson => ({
  id: "l1", botId: "b1", status: "kept", text: "Offer at most 10% off.", signal: "edited", about: "Send an email", forEveryone: false,
  createdAt: "2026-12-20T09:00:00Z", didntStick: false, canAnswer: false, canChange: true, canTeachEveryone: true, replaces: { everyone: [], own: [] }, ...patch,
});
const people = { taughtBy: "Sara", changedBy: "You" };

describe("a lesson in words", () => {
  it("says what the person did", () => {
    expect(whatHappened(lesson(), "You")).toBe("You changed “Send an email” before approving it.");
    expect(whatHappened(lesson({ signal: "denied" }), "Sara")).toBe("Sara said no to “Send an email”.");
    expect(whatHappened(lesson({ signal: "undone" }), "You")).toBe("You undid “Send an email”.");
    expect(whatHappened(lesson({ signal: "told", about: "" }), "You")).toBe("You asked for this.");
  });

  it("says what an answer did, and in whose chats", () => {
    expect(lessonOutcome(lesson(), "Sam", people)).toBe("Remembered. Sam works this way from its next task on, in your own chats.");
    expect(lessonOutcome(lesson({ forEveryone: true }), "Sam", people)).toMatch(/, in everyone's chats\.$/);
    expect(lessonOutcome(lesson({ status: "declined" }), "Sam", people)).toBe("Just this once. Sam won't bring this up again.");
    expect(lessonOutcome(lesson({ status: "removed" }), "Sam", people)).toBe("You removed this. Sam doesn't work by it any more.");
    expect(lessonOutcome(lesson({ status: "suggested" }), "Sam", people)).toBe("Sam asked Sara whether to always do it like this.");
  });

  it("keeps somebody's own lesson theirs", () => {
    expect(lessonOutcome(lesson({ text: "" }), "Sam", people)).toBe("Sara keeps what Sam learned from this for their own chats.");
  });

  it("your own never replaces everyone's", () => {
    const everyones = { id: "l0", text: "Offer 15%.", forEveryone: true };
    const asked = lesson({ status: "suggested", replaces: { everyone: [everyones], own: [] } });
    expect([takesPlaceOf(asked, true), staysBeside(asked, true)]).toEqual([[everyones], []]);
    expect([takesPlaceOf(asked, false), staysBeside(asked, false)]).toEqual([[], [everyones]]);
  });

  it("a yes says which words were read, its own and the ones it replaces", () => {
    const old = { id: "l0", text: "Offer 15%.", forEveryone: false };
    const asked = lesson({ status: "suggested", replaces: { everyone: [], own: [old] } });
    expect(yesTo(asked)).toEqual({ answer: "remember", text: "Offer at most 10% off.", forEveryone: false, replaces: [{ id: "l0", text: "Offer 15%." }] });
    expect(yesTo(asked, { text: "Mine.", forEveryone: true })).toEqual({ answer: "remember", text: "Mine.", forEveryone: true, replaces: [] });
    expect(yesTo(asked, { keepBoth: true })).toEqual({ answer: "remember", text: "Offer at most 10% off.", forEveryone: false, replaces: [], keepBoth: true });
    expect(yesTo(asked, { forEveryone: true, keepBoth: true })).not.toHaveProperty("keepBoth"); // there it takes nothing's place
    expect(whatPuttingBackDoes(asked)).toBe("This brings back “Offer at most 10% off.” and removes “Offer 15%.”");
  });

  it("counts only what was worth counting", () => {
    expect(correctionsLine({ before: { corrected: 6, actions: 20 }, now: { corrected: 1, actions: 18 } })).toBe("Corrected 6 of 20 actions in its first month, 1 of 18 in the last 30 days.");
    expect(correctionsLine({ now: { corrected: 0, actions: 12 } })).toBe("Corrected 0 of 12 actions in the last 30 days.");
    expect(correctionsLine({ before: { corrected: 6, actions: 20 } })).toMatch(/Too few since then/);
    expect(correctionsLine({})).toBeUndefined();
  });

  it("mentions the room only when it's running out", () => {
    const everyone = { lessons: 4, mostLessons: 12, characters: 400, mostCharacters: 1200 };
    const own = { lessons: 2, mostLessons: 8, characters: 100, mostCharacters: 800 };
    expect(roomLines({ everyone, own })).toEqual([]);
    expect(roomLines({ everyone: { ...everyone, characters: 1000 }, own })).toEqual(["Nearly full: 4 of 12 lessons for everyone. Short ones leave more room."]);
    expect(roomLines({ everyone, own: { ...own, lessons: 8 } })).toEqual(["No room for more lessons for your own chats. Remove one of those before you teach it another."]);
  });
});
