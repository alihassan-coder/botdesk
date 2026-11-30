import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ChatSkeleton, MessagesSkeleton, PageSkeleton, SettingsSectionSkeleton } from "./page-skeletons";

const bars = (root: HTMLElement) => [...root.querySelectorAll<HTMLElement>("[data-slot=skeleton]")];

describe("page skeletons", () => {
  it.each([
    ["Loading the chat", <ChatSkeleton key="chat" />],
    ["Loading messages", <MessagesSkeleton key="messages" isGroup />],
    ["Loading the page", <PageSkeleton key="page" />],
    ["Loading settings", <SettingsSectionSkeleton key="settings" />],
  ])("%s: one status for screen readers, its bars hidden from them and still for reduced motion", (label, skeleton) => {
    const { container } = render(skeleton);
    expect(screen.getByRole("status", { name: label })).toBeInTheDocument();
    expect(bars(container).length).toBeGreaterThan(0);
    for (const bar of bars(container)) {
      expect(bar.closest("[aria-hidden=true]")).not.toBeNull();
      expect(bar).toHaveClass("motion-reduce:animate-none");
    }
  });

  it("draws the chat's details pane at the width given, and leaves it out when it's closed", () => {
    const { rerender } = render(<ChatSkeleton paneWidth={420} />);
    expect(screen.getByRole("status").querySelector<HTMLElement>("[style]")?.style.width).toBe("420px");
    rerender(<ChatSkeleton paneOpen={false} />);
    expect(screen.getByRole("status").querySelector("[style]")).toBeNull();
  });

  it("puts the page's title in the header when the route knows it", () => {
    render(<PageSkeleton label="Loading the tools" title="Review tools" />);
    expect(screen.getByRole("status", { name: "Loading the tools" })).toHaveTextContent("Review tools");
  });
});
