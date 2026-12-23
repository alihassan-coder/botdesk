import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderUI } from "@/test/render";
import { JobScene } from "./job-scene";
import { STAY } from "./job-story";

/** Runs the story's clock until it has nothing left to wait for. */
function playOn() {
  for (let i = 0; i < Object.keys(STAY).length + 1; i++) act(() => void vi.advanceTimersByTime(4000));
}

describe("JobScene", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  function start() {
    renderUI(<JobScene>words</JobScene>);
    fireEvent.click(screen.getByRole("button", { name: "Play it from the start" }));
    playOn();
  }

  it("plays the job and waits for your yes, then sends and shows the receipt", () => {
    start();
    expect(screen.getByRole("group", { name: "Approval: Send an email to Vicky (Globex)" })).toBeVisible();
    expect(screen.queryByText("Approved by you")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(screen.getByText("Approved by you")).toHaveFocus();
    playOn();

    expect(screen.getByText("Checked by GPT · 1 confirmed · 1 not confirmed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Play it from the start" })).toBeInTheDocument();
  });

  it("sends nothing when you say no", () => {
    start();
    fireEvent.click(screen.getByRole("button", { name: "Deny" }));
    playOn();

    expect(screen.getByText("Denied by you. Nothing was sent.")).toBeInTheDocument();
    expect(screen.getByText("Okay, I didn't send it. Tell me what to change.")).toBeInTheDocument();
    // Its place on the desk stays, but nobody can reach it.
    expect(screen.getByText("Email to vicky@globex.example").closest("[inert]")).not.toBeNull();
  });
});
