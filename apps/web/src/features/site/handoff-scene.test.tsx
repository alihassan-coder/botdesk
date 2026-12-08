import { act, fireEvent, render, screen, within } from "@testing-library/react";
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
  vi.useRealTimers();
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

  it("plays another job from the start when you pick it, and its approval works", () => {
    vi.useFakeTimers();
    render(<HandoffScene />);
    act(() => vi.advanceTimersByTime(5000));
    expect(screen.getByText("Needs your approval")).toBeInTheDocument();

    const jobs = screen.getByRole("radiogroup", { name: "Try a job" });
    fireEvent.click(within(jobs).getByRole("radio", { name: "Inbox cleanup" }));
    expect(within(jobs).getByRole("radio", { name: "Inbox cleanup" })).toHaveAttribute("aria-checked", "true");
    // Back to the start: nothing waits for you until the new job has played.
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Replay" })).not.toBeInTheDocument();

    act(() => vi.advanceTimersByTime(150)); // the old job fades out
    act(() => vi.advanceTimersByTime(5000));
    expect(screen.getByText("Clean up my inbox before Monday.")).toBeVisible();
    expect(screen.getByText("Get me ready for Thursday's Globex meeting.")).not.toBeVisible();
    expect(screen.getByText("Expense Manager")).toBeInTheDocument();
    expect(screen.queryByText("Sales Outbound")).not.toBeInTheDocument();
    expect(screen.getByText("Filed 14 receipts")).toBeInTheDocument();
    expect(screen.getByText("On it. Three tasks, one inbox.")).toBeInTheDocument();

    const card = screen.getByRole("group", { name: "Approval: Archive 340 emails" });
    fireEvent.click(within(card).getByRole("button", { name: "Approve" }));
    expect(screen.getByText("Approved by you. Inbox Manager archived 340 emails.")).toHaveFocus();
    expect(screen.getByText("Archived 340 emails")).toBeInTheDocument();
    expect(screen.getByText("All done. 18 emails still need you.")).toBeInTheDocument();
  });

  it("with reduced motion, picking a job shows its last frame at once", async () => {
    preferReducedMotion();
    const user = userEvent.setup();
    render(<HandoffScene />);

    await user.click(screen.getByRole("radio", { name: "New leads" }));

    expect(screen.getByText("Find 20 new leads like Globex.")).toBeVisible();
    expect(screen.getByText("Found 23 companies")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "New leads" })).toHaveFocus();
    const card = screen.getByRole("group", { name: "Approval: Send 20 intro emails" });
    await user.click(within(card).getByRole("button", { name: "Deny" }));
    expect(screen.getByText("Denied by you. Nothing was sent.")).toHaveFocus();
    expect(screen.getByText("Kept the 20 drafts")).toBeInTheDocument();
  });
});
