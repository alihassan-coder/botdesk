import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions } from "@/data/store";
import { AuthGate } from "./auth-gate";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));

beforeEach(() => replace.mockClear());

describe("AuthGate", () => {
  it("keeps the page rendered but hidden until you're signed in; signed out on the app's home, you get the landing page", () => {
    window.history.pushState({}, "", "/home");
    try {
      render(<AuthGate><p>The page</p></AuthGate>);

      // Rendered (Next.js prerenders every route segment under the gate), but not shown or usable.
      expect(screen.getByText("The page", { selector: "p" })).not.toBeVisible();
      expect(screen.getByLabelText("Loading botdesk")).toBeInTheDocument();
      expect(replace).toHaveBeenCalledWith("/");
    } finally {
      window.history.pushState({}, "", "/");
    }
  });

  it("in the desktop app, signed out on the app's home, you get sign-in instead of the landing page", () => {
    window.history.pushState({}, "", "/home");
    (window as { botdesk?: unknown }).botdesk = { isDesktop: true, version: "0.1.0", notify: vi.fn(), setWaitingCount: vi.fn() };
    try {
      render(<AuthGate><p>The page</p></AuthGate>);
      expect(replace).toHaveBeenCalledWith(`/sign-in?next=${encodeURIComponent("/home")}`);
    } finally {
      delete (window as { botdesk?: unknown }).botdesk;
      window.history.pushState({}, "", "/");
    }
  });

  it("sends you to sign in from any other page, and back there afterwards", () => {
    window.history.pushState({}, "", "/approvals?tab=mine");
    try {
      render(<AuthGate><p>The page</p></AuthGate>);
      expect(replace).toHaveBeenCalledWith(`/sign-in?next=${encodeURIComponent("/approvals?tab=mine")}`);
    } finally {
      window.history.pushState({}, "", "/");
    }
  });

  it("shows the page once you're signed in", async () => {
    await actions.signIn("ali@acme.dev", "botdesk123");
    render(<AuthGate><p>The page</p></AuthGate>);

    expect(screen.getByText("The page")).toBeVisible();
    expect(screen.queryByLabelText("Loading botdesk")).not.toBeInTheDocument();
    expect(replace).not.toHaveBeenCalled();
  });
});
