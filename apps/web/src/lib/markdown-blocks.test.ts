import { describe, expect, it } from "vitest";
import { closeIncomplete, splitBlocks } from "./markdown-blocks";

describe("splitBlocks", () => {
  it("splits a reply into its top-level blocks at blank lines", () => {
    expect(splitBlocks("## Plan\n\nFirst paragraph\nstill first.\n\n\nSecond.")).toEqual(["## Plan", "First paragraph\nstill first.", "Second."]);
  });

  it("keeps a code block whole, blank lines and all", () => {
    const code = "```ts\nconst a = 1;\n\nconst b = 2;\n```";
    expect(splitBlocks(`Here:\n\n${code}\n\nDone.`)).toEqual(["Here:", code, "Done."]);
  });

  it("keeps a loose list whole, and an item's indented second paragraph with it", () => {
    const list = "1. First\n\n2. Second\n\n   more about the second\n\n3. Third";
    expect(splitBlocks(`${list}\n\nAfter.`)).toEqual([list, "After."]);
  });

  it("keeps a table whole and an unfinished code block open", () => {
    expect(splitBlocks("| a | b |\n| --- | --- |\n| 1 | 2 |")).toEqual(["| a | b |\n| --- | --- |\n| 1 | 2 |"]);
    expect(splitBlocks("Look:\n\n```py\nprint(1)\n\n")).toEqual(["Look:", "```py\nprint(1)\n\n"]);
  });
});

describe("closeIncomplete: a block still being written never shows half its markdown", () => {
  it("closes bold, strikethrough and inline code that haven't closed yet", () => {
    expect(closeIncomplete("This is **really")).toBe("This is **really**");
    expect(closeIncomplete("Run `npm te")).toBe("Run `npm te`");
    expect(closeIncomplete("**Run `npm")).toBe("**Run `npm`**");
    expect(closeIncomplete("an ~~old")).toBe("an ~~old~~");
    expect(closeIncomplete("**done** and `ok`")).toBe("**done** and `ok`");
  });

  it("shows a half-written link as its words until its address is complete", () => {
    expect(closeIncomplete("See [the error dash")).toBe("See the error dash");
    expect(closeIncomplete("See [the error dashboard](https://exa")).toBe("See the error dashboard");
    expect(closeIncomplete("See [the dashboard](https://example.com) now")).toBe("See [the dashboard](https://example.com) now");
  });

  it("holds a table back until its header row and divider are in", () => {
    expect(closeIncomplete("| Step | Owner |")).toBe("");
    expect(closeIncomplete("Plan:\n| Step | Owner | Time |\n| --- | ---")).toBe("Plan:"); // divider not finished: not a table yet
    expect(closeIncomplete("| Step | Owner |\n| --- | --- |\n| Fix | Coder")).toBe("| Step | Owner |\n| --- | --- |\n| Fix | Coder");
  });

  it("drops a bare marker that has no words yet: a heading's #, a list's dash, a rule's start", () => {
    expect(closeIncomplete("Intro\n##")).toBe("Intro");
    expect(closeIncomplete("- one\n- ")).toBe("- one");
    expect(closeIncomplete("Done\n--")).toBe("Done");
  });

  it("leaves an unfinished code block alone: it already shows as code", () => {
    expect(closeIncomplete("```ts\nconst a = **b")).toBe("```ts\nconst a = **b");
  });
});
