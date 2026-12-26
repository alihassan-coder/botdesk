import { describe, expect, it } from "vitest";
import type { Lesson } from "@/data/types";
import { correctionsLine, lessonOutcome, roomLine, whatHappened, whatItReplaces } from "./lesson-text";

const lesson = (patch: Partial<Lesson> = {}): Lesson => ({
  id: "l1", botId: "b1", status: "kept", text: "Offer at most 10% off.", signal: "edited", about: "Send an email", forEveryone: false,
  createdAt: "2026-12-20T09:00:00Z", didntStick: false, canAnswer: false, canChange: true, canTeachEveryone: true, ...patch,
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
    const old = { id: "l0", text: "Offer 15%.", forEveryone: true };
    expect(whatItReplaces(old, true).before).toBe("It takes the place of:");
    expect(whatItReplaces(old, false).after).toBe("In your own chats, yours counts instead.");
    expect(whatItReplaces({ ...old, forEveryone: false }, false).after).toBe("");
  });

  it("counts only what was worth counting", () => {
    expect(correctionsLine({ before: { corrected: 6, actions: 20 }, now: { corrected: 1, actions: 18 } })).toBe("Corrected 6 of 20 actions in its first month, 1 of 18 in the last 30 days.");
    expect(correctionsLine({ now: { corrected: 0, actions: 12 } })).toBe("Corrected 0 of 12 actions in the last 30 days.");
    expect(correctionsLine({ before: { corrected: 6, actions: 20 } })).toMatch(/Too few since then/);
    expect(correctionsLine({})).toBeUndefined();
  });

  it("mentions the room only when it's running out", () => {
    const room = { lessons: 4, mostLessons: 20, characters: 400, mostCharacters: 2000 };
    expect(roomLine(room)).toBeUndefined();
    expect(roomLine({ ...room, characters: 1700 })).toBe("Nearly full: 4 of 20 lessons. Short ones leave more room.");
    expect(roomLine({ ...room, lessons: 20 })).toBe("It's full. Remove one before you teach it another.");
  });
});
