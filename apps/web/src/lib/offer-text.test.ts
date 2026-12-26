import { describe, expect, it } from "vitest";
import type { Offer } from "@/data/types";
import { everyWords, offerOutcome, whatItNoticed, whatStaysTrue } from "./offer-text";

const KARACHI = "Asia/Karachi"; // five hours ahead
const offer = (patch: Partial<Offer> = {}): Offer => ({
  id: "o1", botId: "b1", status: "open", name: "New emails", words: "Sum up my new emails", cron: "0 9 * * 1-5", timezone: KARACHI, createdAt: "2026-12-18T04:06:00Z",
  askedAt: ["2026-12-16T04:05:00Z", "2026-12-17T04:20:00Z", "2026-12-18T04:05:00Z"], ...patch,
});
const FRIDAY = Date.parse("2026-12-18T04:10:00Z");

describe("what it noticed", () => {
  it("names the days, and today", () => {
    expect(whatItNoticed(offer(), FRIDAY)).toBe("You asked this on Wednesday, Thursday and today, at about 9 AM.");
  });

  it("read a day later, today was Friday", () => {
    expect(whatItNoticed(offer(), Date.parse("2026-12-19T04:10:00Z"))).toBe("You asked this on Wednesday, Thursday and Friday, at about 9 AM.");
  });

  it("read much later, the days are dates", () => {
    expect(whatItNoticed(offer(), Date.parse("2027-01-10T04:10:00Z"))).toBe("You asked this on December 16, 17 and 18, at about 9 AM.");
    const overNewYear = offer({ askedAt: ["2026-12-30T04:05:00Z", "2026-12-31T04:05:00Z", "2027-01-01T04:05:00Z"] });
    expect(whatItNoticed(overNewYear, Date.parse("2027-01-10T04:10:00Z"))).toBe("You asked this on December 30, 31 and January 1, at about 9 AM.");
  });

  it("the same weekday three weeks running", () => {
    const weekly = offer({ cron: "30 17 * * 5", askedAt: ["2026-12-04T12:35:00Z", "2026-12-11T12:31:00Z", "2026-12-18T12:40:00Z"] });
    expect(whatItNoticed(weekly, FRIDAY)).toBe("You asked this three Fridays in a row, at about 5:30 PM.");
  });

  it("says so when the times were far apart, in the person's own time zone", () => {
    const apart = offer({ askedAt: ["2026-12-16T06:40:00Z", "2026-12-17T04:05:00Z", "2026-12-18T04:10:00Z"] });
    expect(whatItNoticed(apart, FRIDAY)).toBe("You asked this on Wednesday, Thursday and today, between 9:05 AM and 11:40 AM.");
  });
});

it("a schedule inside a sentence", () => {
  expect(["0 9 * * 1-5", "30 7 * * *", "0 17 * * 5", "0 9 * * 0"].map(everyWords)).toEqual([
    "every weekday at 9 AM", "every day at 7:30 AM", "every Friday at 5 PM", "every Sunday at 9 AM",
  ]);
});

it("what stays true, for how much the bot may do and where it works", () => {
  expect(whatStaysTrue("ask-before-acting", "openai:gpt-5.5")).toBe("It still asks you before it sends or changes anything in your apps.");
  expect(whatStaysTrue("read-only", "")).toMatch(/changes and sends nothing/);
  expect(whatStaysTrue("autonomous", "")).toMatch(/sends without asking/);
  expect(whatStaysTrue("full-access", "desktop:claude-code/opus")).toBe(
    "It still does everything without asking. It works through Claude Code on your computer, so it can only start while that computer is on.",
  );
});

describe("what became of it", () => {
  const yes = offer({ status: "accepted", routineId: "r1" });
  const routine = { cron: "0 8 * * *", schedule: "Every day at 8 AM", enabled: true };

  it("a yes says when the routine runs as it is now, not as it was offered", () => {
    expect(offerOutcome(yes, "Scout", routine)).toBe("Scout does this by itself now, every day at 8 AM.");
    expect(offerOutcome(yes, "Scout", { ...routine, enabled: false })).toBe("This is a routine now, but it's switched off.");
    expect(offerOutcome(yes, "Scout", undefined)).toBe("Scout does this by itself now.");
  });

  it("a routine that's deleted, and a no", () => {
    expect(offerOutcome(offer({ status: "accepted" }), "Scout", undefined)).toBe("You said yes. The routine was deleted since, so Scout waits for you to ask.");
    expect(offerOutcome(offer({ status: "declined" }), "Scout", undefined)).toBe("Scout waits for you to ask, and won't offer this again.");
  });
});
