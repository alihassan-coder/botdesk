import { describe, expect, it } from "vitest";
import { failedSteps, standsOut, stepsSummary, stepWords } from "./tool-words";

const step = (tool: string, args?: Record<string, unknown>, status: "running" | "succeeded" | "failed" | "denied" | "unknown" = "succeeded") => ({ tool, args, status });

describe("what a bot did, in a person's words", () => {
  it("says what it searched for, read and saved", () => {
    expect(stepWords(step("gmail.search", { query: "invoices" }))).toBe("Searched the inbox for “invoices”");
    expect(stepWords(step("web.search", { query: "best CRM" }))).toBe("Searched the web for “best CRM”");
    expect(stepWords(step("web.read", { url: "https://www.example.com/pricing?ref=1" }))).toBe("Read example.com");
    expect(stepWords(step("files.save", { path: "reports/march.csv" }))).toBe("Saved march.csv");
    expect(stepWords(step("files.send", { path: "march.xlsx" }))).toBe("Sent march.xlsx");
    expect(stepWords(step("files.fetch"))).toBe("Got a file onto the computer");
    expect(stepWords(step("workshop.write", { path: "reports/march.xlsx" }))).toBe("Made march.xlsx");
    expect(stepWords(step("workshop.run_at_openai", { task: "Add it up." }))).toBe("Worked it out with code at OpenAI");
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
  });

  it("is about what worked, and says how many didn't", () => {
    const steps = [step("web.read", {}, "failed"), step("web.search", { query: "CRM" }), step("web.read", {}, "denied")];
    expect(stepsSummary(steps)).toBe("Searched the web for “CRM”");
    expect(failedSteps(steps)).toBe("1 didn't work, 1 wasn't allowed");
    const none = [step("web.read", {}, "failed"), step("web.read", {}, "failed")];
    expect(stepsSummary(none)).toBe("Tried 2 things that didn't work");
    expect(failedSteps(none)).toBe("");
    const refused = [step("web.read", {}, "denied"), step("web.read", {}, "denied")];
    expect(stepsSummary(refused)).toBe("Wasn't allowed to do 2 things");
    expect(failedSteps(refused)).toBe("");
    expect([stepsSummary([none[0], refused[0]]), failedSteps([none[0], refused[0]])]).toEqual(["Tried 1 thing that didn't work", "1 wasn't allowed"]);
  });

  it("names an app connected by its API, and shows what was changed there on its own", () => {
    const apps = { "api-1a2b3c4d": "Acme shop" };
    const [look, read, change] = ["look_up", "read", "change"].map((name) => step(`api-1a2b3c4d.${name}`));
    expect([look, read, change].map((each) => stepWords(each, apps))).toEqual(["Looked up how Acme shop works", "Read from Acme shop", "Changed something in Acme shop"]);
    expect(stepWords(step("api-1a2b3c4d.change", {}, "failed"), apps)).toBe("Couldn't change something in Acme shop");
    expect(stepsSummary([look, read, read], apps)).toBe("Looked up how Acme shop works and 2 more steps");
    expect(stepsSummary([read, read, read], apps)).toBe("Read from Acme shop 3 times");
    expect(stepWords(read)).toBe("Read from an app"); // removed since
    expect([look, read, change].map(standsOut)).toEqual([false, false, true]);
  });

  it("names what changed something before what only looked", () => {
    expect(stepsSummary([step("browser.open"), step("browser.click"), step("browser.read")])).toBe("Clicked on the page and 2 more steps");
  });

  it("never folds away a step that sent, deleted or changed something, or that we can't tell about", () => {
    for (const tool of ["gmail.send", "gmail.send_draft", "gmail.trash", "files.delete", "platform.edit_bot", "mcp-1a2b.create_issue"]) expect(standsOut(step(tool))).toBe(true);
    for (const tool of ["gmail.search", "web.read", "files.save", "computer.run", "platform.list_bots", "local.codex.shell"]) expect(standsOut(step(tool))).toBe(false);
    expect(standsOut(step("web.read", {}, "unknown"))).toBe(true);
    expect(standsOut(step("gmail.send", {}, "denied"))).toBe(false); // it didn't happen
  });
});
