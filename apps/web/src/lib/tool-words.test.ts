import { describe, expect, it } from "vitest";
import { failedSteps, stepsSummary, stepWords } from "./tool-words";

const step = (tool: string, args?: Record<string, unknown>, status: "running" | "succeeded" | "failed" | "denied" | "unknown" = "succeeded") => ({ tool, args, status });

describe("what a bot did, in a person's words", () => {
  it("says what it searched for, read and saved", () => {
    expect(stepWords(step("gmail.search", { query: "invoices" }))).toBe("Searched the inbox for “invoices”");
    expect(stepWords(step("web.search", { query: "best CRM" }))).toBe("Searched the web for “best CRM”");
    expect(stepWords(step("web.read", { url: "https://www.example.com/pricing?ref=1" }))).toBe("Read example.com");
    expect(stepWords(step("files.save", { path: "reports/march.csv" }))).toBe("Saved march.csv");
  });

  it("still reads well when it isn't known what the call was about (a reply saved before this)", () => {
    expect(stepWords(step("gmail.search"))).toBe("Searched the inbox");
    expect(stepWords(step("web.read", { url: "not an address" }))).toBe("Read a web page");
    expect(stepWords(step("files.read"))).toBe("Read a file");
  });

  it("follows how the step is going", () => {
    expect(stepWords(step("gmail.send", {}, "running"))).toBe("Sending an email");
    expect(stepWords(step("gmail.send", {}, "failed"))).toBe("Couldn't send an email");
    expect(stepWords(step("gmail.send", {}, "denied"))).toBe("Wasn't allowed to send an email");
    expect(stepWords(step("gmail.send", {}, "unknown"))).toBe("Tried to send an email. It may have been done");
  });

  it("uses a tool's own name when it's one we don't know, and a local agent's own words", () => {
    expect(stepWords(step("mcp-1a2b.search_issues", { query: "login bug" }))).toBe("Used Search issues for “login bug”");
    expect(stepWords(step("local.claude-code.edit", { title: "Edit src/app.ts" }))).toBe("Edit src/app.ts");
  });

  it("cuts a long search short", () => {
    expect(stepWords(step("web.search", { query: "a".repeat(200) })).length).toBeLessThan(90);
  });
});

describe("several steps in one line", () => {
  it("counts the same step", () => {
    expect(stepsSummary([step("computer.run"), step("computer.inspect"), step("computer.run")])).toBe("Ran 3 commands");
    expect(stepsSummary([step("gmail.read_thread"), step("gmail.read_thread")])).toBe("Read 2 emails");
  });

  it("says the first and how many more otherwise", () => {
    expect(stepsSummary([step("gmail.search", { query: "invoices" }), step("gmail.read_thread")])).toBe("Searched the inbox for “invoices” and 1 more step");
    expect(stepsSummary([step("mcp-1.a"), step("mcp-1.b"), step("mcp-1.c")])).toBe("Used A and 2 more steps");
  });

  it("is about what worked, and says how many didn't", () => {
    const steps = [step("web.read", {}, "failed"), step("web.search", { query: "CRM" }), step("web.read", {}, "denied")];
    expect(stepsSummary(steps)).toBe("Searched the web for “CRM”");
    expect(failedSteps(steps)).toBe("2 didn't work");
    const none = [step("web.read", {}, "failed"), step("web.read", {}, "failed")];
    expect(stepsSummary(none)).toBe("Tried 2 things that didn't work");
    expect(failedSteps(none)).toBe("");
  });
});
