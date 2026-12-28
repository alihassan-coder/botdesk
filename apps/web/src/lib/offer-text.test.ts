import { describe, expect, it } from "vitest";
import type { Offer } from "@/data/types";
import { everyWords, offerOutcome, whatItNoticed, whatStaysTrue, whatYouHave } from "./offer-text";

const KARACHI = "Asia/Karachi"; // five hours ahead
const offer = (patch: Partial<Offer> = {}): Offer => ({
  id: "o1", botId: "b1", status: "open", name: "New emails", words: "Sum up my new emails", cron: "0 9 * * 1-5", timezone: KARACHI, createdAt: "2026-12-18T04:06:00Z",
  securityLevel: "ask-before-acting", withoutAsking: [], teammates: [], otherTeammates: false,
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

describe("what it does without asking", () => {
  it("asks, when nothing was always allowed", () => {
    expect(whatStaysTrue(offer())).toBe("It asks you before it sends or changes anything in your apps.");
  });

  it("names what was always allowed: it never says that it asks for those", () => {
    expect(whatStaysTrue(offer({ withoutAsking: ["Send an email (sales@acme.dev)"] }))).toBe(
      "It does this without asking: Send an email (sales@acme.dev). It asks you before anything else it sends or changes.",
    );
    expect(whatStaysTrue(offer({ withoutAsking: ["A", "B", "C", "D", "E", "F", "G"] }))).toMatch(/: A, B, C, D, E and 2 more\. /);
  });

  it("goes by the level", () => {
    expect(whatStaysTrue(offer({ securityLevel: "read-only" }))).toMatch(/changes and sends nothing/);
    expect(whatStaysTrue(offer({ securityLevel: "autonomous" }))).toMatch(/^It does this without asking: send and change things in your apps\./);
    expect(whatStaysTrue(offer({ securityLevel: "full-access" }))).toMatch(/^It does everything without asking/);
  });

  it("on Autonomous, what only you allowed on your computer", () => {
    const words = whatStaysTrue(offer({ securityLevel: "autonomous", withoutAsking: ["Run a command with Claude Code (pnpm test, Ali's PC)"] }));
    expect(words).toContain("You always allowed this too: Run a command with Claude Code (pnpm test, Ali's PC). It asks you before it spends");
  });

  it("names the teammates that did a part of it", () => {
    const teammates = [{ name: "Sales", withoutAsking: ["Send an email (sales@acme.dev)"] }];
    expect(whatStaysTrue(offer({ teammates }))).toBe(
      "Its teammate Sales does this without asking: Send an email (sales@acme.dev). You're asked before anything else they send or change.",
    );
    expect(whatStaysTrue(offer({ teammates, withoutAsking: ["Add a label"] }))).toMatch(/^It does this without asking: Add a label\. Its teammate Sales does this without asking: /);
    expect(whatStaysTrue(offer({ teammates, securityLevel: "autonomous" }))).toMatch(/Its teammate Sales does this without asking: Send an email/);
  });

  it("never says that you're asked first when nobody knows which teammate it asks", () => {
    const words = whatStaysTrue(offer({ otherTeammates: true }));
    expect(words).toBe("A teammate it asks follows its own rules and may not ask you first. What it sends or changes itself waits for your yes.");
    expect(words).not.toMatch(/asks you before|You're asked/);
    const teammates = [{ name: "Sales", withoutAsking: ["Send an email"] }];
    expect(whatStaysTrue(offer({ teammates, otherTeammates: true, withoutAsking: ["Add a label"] }))).toBe(
      "It does this without asking: Add a label. Its teammate Sales does this without asking: Send an email. " +
      "Any other teammate it asks follows its own rules and may not ask you first. Anything else it sends or changes itself waits for your yes.",
    );
    expect(whatStaysTrue(offer({ otherTeammates: true, securityLevel: "autonomous" }))).toMatch(/A teammate it asks follows its own rules and may not ask you first\.$/);
    expect(whatStaysTrue(offer({ otherTeammates: true, securityLevel: "read-only" }))).not.toMatch(/teammate/);
  });

  it("says when it needs your computer", () => {
    expect(whatStaysTrue(offer({ computerAgent: "claude-code" }))).toMatch(/It works through Claude Code on your computer, so it can only start while that computer is on\.$/);
  });
});

it("the routines you have with the bot, with their times", () => {
  const morning = { name: "Mails", cron: "0 8 * * *", schedule: "", timezone: KARACHI, enabled: true };
  expect(whatYouHave([], "Scout", KARACHI)).toBe("");
  expect(whatYouHave([morning], "Scout", KARACHI)).toBe("You already have a routine with Scout: “Mails” (every day at 8 AM).");
  const others = [{ ...morning, name: "Old", enabled: false }, morning, { ...morning, name: "Report", cron: "0 17 * * 5", timezone: "America/New_York" }];
  expect(whatYouHave(others, "Scout", KARACHI)).toBe(
    "You already have 3 routines with Scout: “Mails” (every day at 8 AM), “Report” (every Friday at 5 PM, New York time) and “Old” (off).",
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
