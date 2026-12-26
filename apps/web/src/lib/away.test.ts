import { describe, expect, it } from "vitest";
import { approvals, awayReport } from "@/data/mock/fixtures";
import { awayCounts, awayFor, awayHeadline, awaySize, fromUtcMinute, nothingNew, routineLink, toUtcMinute } from "./away";

const none = { done: 0, answered: 0, failed: 0, needsYou: 0 };

describe("the away report's headline", () => {
  it("leaves out what there is none of", () => {
    expect(awayHeadline({ ...none, done: 4, needsYou: 1 })).toBe("4 done, 1 needs you");
    expect(awayHeadline({ ...none, answered: 2, failed: 1, needsYou: 3 })).toBe("2 answered, 1 didn't work, 3 need you");
  });

  it("counts only the approvals still waiting", () => {
    const waiting = awayReport.approvalIds.length;
    expect(waiting).toBeGreaterThan(1);
    expect(awayCounts(awayReport, approvals).needsYou).toBe(waiting);
    const decided = approvals.map((a) => (a.id === "a_1" ? { ...a, status: "approved" as const } : a));
    expect(awayCounts(awayReport, decided).needsYou).toBe(waiting - 1);
  });

  it("takes little room when there were only answers, and none when nothing happened", () => {
    expect(awaySize(none)).toBe("nothing");
    expect(awaySize({ ...none, answered: 3 })).toBe("quiet");
    expect(awaySize({ ...none, answered: 3, failed: 1 })).toBe("full");
  });
});

it("says how long you were away", () => {
  const until = "2026-11-12T08:00:00Z";
  expect(awayFor({ since: "2026-11-12T07:59:50Z", until })).toBe("1 minute");
  expect(awayFor({ since: "2026-11-12T00:10:00Z", until })).toBe("8 hours");
  expect(awayFor({ since: "2026-11-08T08:00:00Z", until })).toBe("4 days");
  expect(nothingNew({ since: "2026-11-12T00:00:00Z", until, approvalIds: [] })).toBe("All quiet: nothing new in the 8 hours since you were last here.");
  expect(nothingNew({ since: until, until, approvalIds: [] })).toBe("You're all caught up.");
  expect(nothingNew({ since: "2026-11-12T00:00:00Z", until, approvalIds: ["a1"] })).toBe("You're all caught up."); // you just decided it
});

it("fills in the new-routine form whatever the request says", () => {
  const link = routineLink({ botId: "b1", name: "Check status", instructions: "Check a&b?\nThen #tell me" });
  const params = new URL(link, "http://test").searchParams;
  expect(params.get("instructions")).toBe("Check a&b?\nThen #tell me");
  expect([params.get("botId"), params.get("name")]).toEqual(["b1", "Check status"]);
});

describe("the daily email's time", () => {
  it.each([
    ["Karachi", -300, "08:00", 180],
    ["New York", 300, "20:30", 90], // past midnight in UTC
    ["Kolkata", -330, "05:00", 1410], // the day before in UTC, on a half hour
  ])("goes to UTC and back in %s", (_place, offset, time, minute) => {
    expect(toUtcMinute(time, offset)).toBe(minute);
    expect(fromUtcMinute(minute, offset)).toBe(time);
  });
});
