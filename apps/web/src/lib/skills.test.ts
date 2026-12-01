import { describe, expect, it } from "vitest";
import { skillNameProblem, toSkillName } from "./skills";

describe("skill names", () => {
  it("what you type becomes lowercase words joined by hyphens", () => {
    expect(toSkillName("Customer Replies")).toBe("customer-replies");
    expect(toSkillName("bug_triage v2!")).toBe("bug-triage-v2");
    expect(toSkillName("a  --  b")).toBe("a-b");
    expect(toSkillName("x".repeat(80))).toHaveLength(64);
  });

  it("only a finished name is refused for its ends", () => {
    expect(skillNameProblem("customer-replies")).toBeNull();
    expect(skillNameProblem("-replies")).toBe("Start with a letter or a digit.");
    expect(skillNameProblem("replies-")).toBe("End with a letter or a digit.");
  });
});
