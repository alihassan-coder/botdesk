import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { LocalAgentLogo } from "./local-agent-logo";

const AGENTS = ["claude-code", "codex", "opencode", "antigravity", "copilot"];

describe("LocalAgentLogo", () => {
  it.each(AGENTS)("draws %s's own logo inline, hidden from screen readers next to its name", (agent) => {
    const { container } = render(<LocalAgentLogo agent={agent} className="size-5" />);
    const svg = container.querySelector("svg")!;
    expect(svg).toHaveAttribute("data-agent-logo", agent);
    expect(svg).toHaveAttribute("aria-hidden", "true");
    expect(svg).toHaveClass("size-5");
    expect(svg.querySelector("path")).not.toBeNull();
    expect(container.querySelector("img, image, use[href^='http']")).toBeNull(); // nothing fetched
  });

  it("falls back to a plain terminal icon for a tool this version doesn't know", () => {
    const { container } = render(<LocalAgentLogo agent="some-new-tool" />);
    expect(container.querySelector("svg")).toHaveAttribute("data-agent-logo", "unknown");
  });

  it("gives two Antigravity logos on one page their own mask and filter ids", () => {
    const { container } = render(
      <>
        <LocalAgentLogo agent="antigravity" />
        <LocalAgentLogo agent="antigravity" />
      </>,
    );
    const ids = [...container.querySelectorAll("mask[id], filter[id]")].map((el) => el.id);
    expect(ids.length).toBeGreaterThan(2);
    expect(new Set(ids).size).toBe(ids.length);
    // Every reference points at an id inside the same logo.
    for (const svg of container.querySelectorAll("svg")) {
      const own = new Set([...svg.querySelectorAll("[id]")].map((el) => el.id));
      const refs = [...svg.querySelectorAll("[mask], [filter]")].map((el) => (el.getAttribute("mask") ?? el.getAttribute("filter"))!.slice(5, -1));
      expect(refs.length).toBeGreaterThan(0);
      for (const ref of refs) expect(own.has(ref)).toBe(true);
    }
  });
});
