import { describe, expect, it } from "vitest";
import { splitLinks } from "./links";

describe("splitLinks", () => {
  it("finds web addresses and leaves the rest as text", () => {
    expect(splitLinks("Docs at https://example.com/docs?a=1#b and more")).toEqual([
      { text: "Docs at " },
      { text: "https://example.com/docs?a=1#b", href: "https://example.com/docs?a=1#b" },
      { text: " and more" },
    ]);
  });

  it("gives a www. address https", () => {
    expect(splitLinks("see www.botdesk.dev")).toEqual([
      { text: "see " },
      { text: "www.botdesk.dev", href: "https://www.botdesk.dev" },
    ]);
  });

  it("keeps punctuation that ends the sentence out of the link", () => {
    expect(splitLinks("Read https://example.com/a.")).toEqual([
      { text: "Read " },
      { text: "https://example.com/a", href: "https://example.com/a" },
      { text: "." },
    ]);
    expect(splitLinks("(https://example.com/x), then")).toEqual([
      { text: "(" },
      { text: "https://example.com/x", href: "https://example.com/x" },
      { text: "), then" },
    ]);
  });

  it("keeps a bracket that belongs to the address", () => {
    const url = "https://en.wikipedia.org/wiki/Bot_(disambiguation)";
    expect(splitLinks(url)).toEqual([{ text: url, href: url }]);
  });

  it("never links other schemes or bare words", () => {
    for (const text of ["javascript:alert(1)", "ftp://files.example", "data:text/html,hi", "example.com", "sara@acme.dev"]) {
      expect(splitLinks(text)).toEqual([{ text }]);
    }
  });

  it("returns plain text as one piece", () => {
    expect(splitLinks("no links here")).toEqual([{ text: "no links here" }]);
  });
});

describe("splitLinks on long text", () => {
  it("stays quick with a very long run of closing brackets", () => {
    const text = `https://example.com/x${")".repeat(100_000)}`;
    const started = performance.now();
    expect(splitLinks(text)[0]).toEqual({ text: "https://example.com/x", href: "https://example.com/x" });
    expect(performance.now() - started).toBeLessThan(500);
  });
});
