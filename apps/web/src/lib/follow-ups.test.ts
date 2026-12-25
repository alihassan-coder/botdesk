import { describe, expect, it } from "vitest";
import type { FollowUp } from "@/data/types";
import { followUpEnd, followUpState, quietChecks } from "./follow-ups";

const NOW = new Date(2026, 10, 16, 14, 0).getTime(); // a Monday, 2 PM here
const at = (days: number, hour = 9) => new Date(2026, 10, 16 + days, hour, 0).toISOString();
const followUp = (fields: Partial<FollowUp> = {}): FollowUp => ({
  id: "f1", botId: "b1", threadId: "t1", requesterId: "u1", title: "Check whether Sara replied", instructions: "Look for Sara's reply.",
  dueAt: at(3), status: "waiting", quietTimes: 0, createdAt: at(0), ...fields,
});

describe("a follow-up in words", () => {
  it("says when the bot comes back", () => {
    expect(followUpState(followUp(), NOW)).toBe("Comes back on Thursday at 9:00 AM");
    expect(followUpState(followUp({ dueAt: at(1) }), NOW, "Sam")).toBe("Sam comes back tomorrow at 9:00 AM");
    expect(followUpState(followUp({ dueAt: at(0, 13) }), NOW)).toBe("Comes back any moment now");
  });

  it("says how it ended, and why when nobody pressed Cancel", () => {
    expect(followUpState(followUp({ status: "came_back", dueAt: at(0), cameBackAt: at(0, 10) }), NOW)).toBe("Came back at 10:00 AM");
    expect(followUpState(followUp({ status: "cancelled" }), NOW)).toBe("Cancelled");
    expect(followUpState(followUp({ status: "cancelled", reason: "Its bot isn't in this chat any more." }), NOW)).toBe("Cancelled. Its bot isn't in this chat any more.");
    expect(followUpState(followUp({ status: "missed", dueAt: at(0), reason: "Sam reached its budget." }), NOW)).toBe("Didn't come back at 9:00 AM. Sam reached its budget.");
  });

  it("sums up the checks that found nothing in one line", () => {
    expect(quietChecks(followUp(), NOW)).toBeUndefined();
    expect(quietChecks(followUp({ quietTimes: 1, cameBackAt: at(-1) }), NOW)).toBe("Looked once, nothing new. Last yesterday at 9:00 AM.");
    expect(quietChecks(followUp({ quietTimes: 3, cameBackAt: at(0, 10) }), NOW)).toBe("Looked 3 times, nothing new. Last at 10:00 AM.");
  });

  it("says when it stops, while it waits", () => {
    expect(followUpEnd(followUp({ until: at(12) }), NOW)).toBe("Stops on Nov 28");
    expect(followUpEnd(followUp({ until: at(12), status: "came_back" }), NOW)).toBeUndefined();
    expect(followUpEnd(followUp(), NOW)).toBeUndefined();
  });
});
