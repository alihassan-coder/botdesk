import { describe, expect, it } from "vitest";
import { parseAnsi, plainText } from "./ansi";

const ESC = "\u001b";

describe("parseAnsi", () => {
  it("turns colour codes into coloured spans and resets them", () => {
    expect(parseAnsi(`${ESC}[32m✓ passes${ESC}[0m and ${ESC}[1;31m✗ fails${ESC}[22m`)).toEqual([
      [
        { text: "✓ passes", color: "green" },
        { text: " and " },
        { text: "✗ fails", color: "red", bold: true },
      ],
    ]);
  });

  it("keeps a colour across lines until it's reset, as a terminal does", () => {
    expect(parseAnsi(`${ESC}[33mwarn\nstill yellow${ESC}[39m\nplain`)).toEqual([
      [{ text: "warn", color: "yellow" }],
      [{ text: "still yellow", color: "yellow" }],
      [{ text: "plain" }],
    ]);
  });

  it("drops cursor moves and titles, and shows only a progress bar's last state", () => {
    const progress = `downloading 10%\rdownloading 60%\rdownloading 100%`;
    expect(parseAnsi(`${ESC}[2K${ESC}[1Gdone${ESC}]0;title${"\u0007"}\n${progress}`)).toEqual([
      [{ text: "done" }],
      [{ text: "downloading 100%" }],
    ]);
  });

  it("knows bright colours, dim text and skips 256-colour codes", () => {
    expect(parseAnsi(`${ESC}[90mgray${ESC}[0m ${ESC}[2mdim${ESC}[0m ${ESC}[38;5;208morange-ish`)).toEqual([
      [{ text: "gray", color: "gray" }, { text: " " }, { text: "dim", dim: true }, { text: " orange-ish" }],
    ]);
  });

  it("handles Windows line endings and empty output", () => {
    expect(parseAnsi("a\r\nb")).toEqual([[{ text: "a" }], [{ text: "b" }]]);
    expect(parseAnsi("")).toEqual([[]]);
  });
});

describe("plainText", () => {
  it("is the output without any escape codes, for copying", () => {
    expect(plainText(`${ESC}[32mok${ESC}[0m\n${ESC}[31mno${ESC}[0m`)).toBe("ok\nno");
  });
});
