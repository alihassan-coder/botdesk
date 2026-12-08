import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { HandoffScene } from "./handoff-scene";

const desktopMatchMedia = window.matchMedia;

/** Pretend the visitor asked for less motion. */
function preferReducedMotion() {
  window.matchMedia = ((query: string) => ({ ...desktopMatchMedia(query), matches: query.includes("reduce") })) as typeof window.matchMedia;
}

afterEach(() => {
  window.matchMedia = desktopMatchMedia;
});

describe("HandoffScene", () => {
  it("plays the hand-off once, then waits for you; Approve finishes the job", async () => {
    vi.useFakeTimers();
    render(<HandoffScene />);

    // Your message is there from the start; the approval isn't yet.
    expect(screen.getByText("Get me ready for Thursday's Globex meeting.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();

    act(() => vi.advanceTimersByTime(5000));
    vi.useRealTimers();
    const user = userEvent.setup();
    expect(screen.getByText("On it. Three tasks.")).toBeInTheDocument();
    expect(screen.getByText("Brief ready")).toBeInTheDocument();
    expect(screen.getByText("Needs your approval")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Approve" }));

    expect(screen.getByText("Approved by you. Inbox Manager sent the reply.")).toHaveFocus();
    expect(screen.getByText("All done. Your notes for Thursday are in Files.")).toBeInTheDocument();
    expect(screen.getByText("Reply sent")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Replay" }));
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    // The Replay button is gone, so focus stays in the scene instead of falling to the page.
    expect(screen.getByRole("region", { name: "A hand-off, played out" })).toHaveFocus();
  });

  it("shows the last frame at once with reduced motion, and Approve still works", async () => {
    preferReducedMotion();
    const user = userEvent.setup();
    render(<HandoffScene />);

    expect(screen.getByText("Needs your approval")).toBeInTheDocument();
    expect(screen.getByText("On it. Three tasks.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Replay" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Deny" }));
    expect(screen.getByText("Denied by you. Nothing was sent.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Start over" }));
    expect(screen.getByRole("button", { name: "Approve" })).toHaveFocus();
  });
});
