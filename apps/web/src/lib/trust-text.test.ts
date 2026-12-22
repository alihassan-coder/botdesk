import { describe, expect, it } from "vitest";
import type { BotTrust, Promotion } from "@/data/types";
import { limitsLine, lostBecause, promotionOutcome, promotionQuestion, recordLine, trustHeadline } from "./trust-text";

const me = { id: "u1", name: "Zara" };
const omar = { id: "u2", name: "Omar" };
const drafts: Promotion = {
  id: "p1", botId: "b1", status: "offered", title: "Draft an email", approvals: 5, approvedByYou: true,
  asksAgainAfter: 5, stillAsksWhenTainted: false, canAnswer: true,
};

describe("recordLine", () => {
  const record = (patch: Partial<Parameters<typeof recordLine>[0]>) => recordLine({ approvedInARow: 0, approvedByYou: false, ...patch }, me.id);

  it.each([
    [{ approvedInARow: 7, approvedByYou: true, last: { status: "approved" as const } }, "You've approved 7 of these in a row"],
    [{ approvedInARow: 7, last: { status: "approved" as const } }, "The last 7 of these were approved without a change"],
    [{ approvedInARow: 1, approvedByYou: true, last: { status: "approved" as const } }, null],
    [{ last: { status: "denied" as const, note: "wrong attachment", by: me } }, "You denied this last time: wrong attachment"],
    [{ last: { status: "denied" as const, by: omar } }, "Omar denied this last time"],
    [{ last: { status: "denied" as const } }, "This was denied last time"],
    [{ last: { status: "edited" as const, by: me } }, "You changed the last one before approving it"],
    [{}, null],
  ])("%o says %s", (patch, line) => expect(record(patch)).toBe(line));
});

describe("what a bot asks", () => {
  it("is about one kind of action, in its own words", () => {
    expect(promotionQuestion(drafts)).toBe("You've approved my last 5 without changing one. May I draft an email without asking, also after I've read an email or a web page?");
    expect(promotionQuestion({ ...drafts, approvedByYou: false, accountLabel: "team@acme.dev" })).toBe(
      "My last 5 were approved without a change. May I draft an email on team@acme.dev without asking, also after I've read an email or a web page?",
    );
    expect(promotionQuestion({ ...drafts, title: "Run a command", commandPrefix: "npm test", approvals: 10, stillAsksWhenTainted: true })).toBe(
      "You've approved my last 10 without changing one. May I run commands starting with “npm test” without asking?",
    );
    expect(promotionQuestion({ ...drafts, title: "PDF export" })).toContain("May I PDF export"); // an acronym keeps its capitals
  });

  it("each answer says what happens now", () => {
    expect(promotionOutcome({ ...drafts, status: "accepted" }, "Scout")).toBe("Scout can draft an email without asking now. One correction from you takes this back.");
    expect(promotionOutcome({ ...drafts, status: "not-yet" }, "Scout")).toBe("Scout keeps asking, and brings this up again after 5 more in a row.");
    expect(promotionOutcome({ ...drafts, status: "never" }, "Scout")).toBe("Scout always asks before this. You can change that in its details.");
    expect(promotionOutcome({ ...drafts, status: "withdrawn" }, "Scout")).toBeNull();
  });

  it("losing it says who and why", () => {
    const lost = (reason: Promotion["reason"], settledBy = me as Promotion["settledBy"]) =>
      lostBecause({ ...drafts, status: "lost", reason, settledBy }, me.id, { here: true, self: "me" });
    expect(lost("denied")).toBe("you denied this one");
    expect(lost("edited", omar)).toBe("Omar changed this one");
    expect(lost("asked")).toBe("you asked me to");
    expect(lost("found-wrong", undefined)).toBe("a check found one that was wrong");
  });
});

describe("the bot's page in a sentence", () => {
  const record = (patch: Partial<BotTrust>): BotTrust => ({
    level: "ask-before-acting", kinds: [], limits: [], latest: [], counts: { approved: 0, edited: 0, denied: 0, expired: 0 }, ...patch,
  });
  const alone = { state: "by-itself" as const, key: "k", title: "Add email labels", canRemove: true, stillAsksWhenTainted: false, approvedInARow: 0, approvalsNeeded: 0, days: 0, daysNeeded: 0 };

  it("says where it stands", () => {
    expect(trustHeadline(record({}))).toBe("New. It asks before everything that leaves BotDesk.");
    expect(trustHeadline(record({ counts: { approved: 1, edited: 0, denied: 0, expired: 0 } }))).toBe("It asks before everything that leaves BotDesk.");
    expect(trustHeadline(record({ kinds: [alone] }))).toBe("It does one thing by itself, and asks before everything else that leaves BotDesk.");
    expect(trustHeadline(record({ kinds: [alone, { ...alone, key: "k2" }] }))).toMatch(/^It does 2 things by itself/);
    expect(trustHeadline(record({ level: "read-only" }))).toBe("Read-only: it changes and sends nothing.");
    expect(trustHeadline(record({ level: "full-access" }))).toBe("Full access: it acts without asking anyone.");
  });

  it("lists what always asks as one phrase", () => {
    expect(limitsLine(["spend", "destructive", "credential", "outside"])).toBe(
      "Spending money, deleting for good, sign-ins and access, and sending after it has read outside text",
    );
    expect(limitsLine(["websites"])).toBe("Clicking and typing on websites");
  });
});
