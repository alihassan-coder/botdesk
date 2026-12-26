import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderUI } from "@/test/render";
import { SettingsNav } from "./settings-nav";

const path = vi.hoisted(() => ({ now: "/settings/you" }));
vi.mock("next/navigation", () => ({ usePathname: () => path.now }));
beforeEach(() => (path.now = "/settings/you"));

describe("Settings' links", () => {
  it("shows four places, and marks the open page", () => {
    renderUI(<SettingsNav />);
    const nav = screen.getByRole("navigation", { name: "Settings sections" });
    expect(within(nav).getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
      "/settings/you", "/settings/you", "/settings/notifications", "/settings/slack", "/settings/team", "/settings/models", "/settings/security",
    ]);
    expect(within(nav).getByRole("link", { name: "Profile & look" })).toHaveAttribute("aria-current", "page");
  });

  it("opens the place you're in, so its other pages are one click away", () => {
    path.now = "/settings/memory";
    renderUI(<SettingsNav />);
    const advanced = screen.getByRole("list", { name: "Advanced" });
    expect(within(advanced).getAllByRole("link").map((link) => link.textContent)).toEqual(["Security", "Memory & history", "Computers"]);
    expect(within(advanced).getByRole("link", { name: "Memory & history" })).toHaveAttribute("aria-current", "page");
    expect(screen.queryByRole("list", { name: "AI" })).not.toBeInTheDocument();
  });
});
