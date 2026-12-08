import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { BotAvatar } from "./bot-avatar";

describe("BotAvatar", () => {
  it("shows a bot's status with its light and names it on hover", () => {
    const { container } = render(<BotAvatar name="Writer" color="rose" status="waiting-approval" />);
    expect(container.querySelector('[title="Needs your approval"]')).not.toBeNull();
    const svg = container.querySelector("svg")!;
    expect(svg).toHaveAttribute("aria-hidden", "true");
    const light = [...svg.querySelectorAll("circle")].find((c) => c.getAttribute("style")?.includes("--bot-light-approval"));
    expect(light).toBeDefined();
    expect(light).not.toHaveAttribute("display", "none");
  });

  it("has no light when no status is given", () => {
    const { container } = render(<BotAvatar name="Writer" color="rose" />);
    const circles = [...container.querySelectorAll("svg g circle")];
    expect(circles.length).toBeGreaterThan(0);
    for (const c of circles) expect(c).toHaveAttribute("display", "none");
  });
});
