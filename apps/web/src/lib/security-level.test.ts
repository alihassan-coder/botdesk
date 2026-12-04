import { describe, expect, it } from "vitest";
import { looserThan, strictestLevel } from "./security-level";

describe("strictestLevel", () => {
  it("picks the most careful level (the organization's ceiling caps a bot)", () => {
    expect(strictestLevel("autonomous", "read-only")).toBe("read-only");
    expect(strictestLevel("ask-before-acting", "autonomous")).toBe("ask-before-acting");
    expect(strictestLevel("autonomous", "autonomous")).toBe("autonomous");
    expect(strictestLevel("autonomous")).toBe("autonomous");
    expect(strictestLevel("full-access", "autonomous")).toBe("autonomous");
    expect(strictestLevel("full-access")).toBe("full-access");
  });
});

describe("looserThan", () => {
  it("is true only for a level that lets the bot do more than the ceiling", () => {
    expect(looserThan("full-access", "autonomous")).toBe(true);
    expect(looserThan("autonomous", "full-access")).toBe(false);
    expect(looserThan("autonomous", "ask-before-acting")).toBe(true);
    expect(looserThan("ask-before-acting", "read-only")).toBe(true);
    expect(looserThan("read-only", "autonomous")).toBe(false);
    expect(looserThan("ask-before-acting", "ask-before-acting")).toBe(false);
  });
});
