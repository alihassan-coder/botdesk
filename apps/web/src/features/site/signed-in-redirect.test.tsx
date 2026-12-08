import { render, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, useAuthStatus, useIsGuest } from "@/data/store";
import { SignedInRedirect } from "./signed-in-redirect";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }) }));

beforeEach(() => replace.mockClear());

describe("SignedInRedirect (on the landing page)", () => {
  it("leaves a signed-out visitor on the landing page", async () => {
    render(<SignedInRedirect />);

    await vi.waitFor(() => expect(renderHook(() => useAuthStatus()).result.current).toBe("signed-out"));
    expect(replace).not.toHaveBeenCalled();
  });

  it("takes someone already signed in on this device to the app's home", async () => {
    await actions.signIn("ali@acme.dev", "botdesk123");
    actions.reset(); // a fresh page load: the session is saved, but not read yet
    render(<SignedInRedirect />);

    await vi.waitFor(() => expect(replace).toHaveBeenCalledWith("/home"));
  });

  it("in the desktop app, goes on to the app even when signed out (the app asks to sign in)", async () => {
    (window as { botdesk?: unknown }).botdesk = { isDesktop: true, version: "0.1.0", notify: vi.fn(), setWaitingCount: vi.fn() };
    try {
      render(<SignedInRedirect />);
      await vi.waitFor(() => expect(replace).toHaveBeenCalledWith("/home"));
    } finally {
      delete (window as { botdesk?: unknown }).botdesk;
    }
  });

  it("leaves a guest exploring the demo on the landing page", async () => {
    await actions.enterGuestMode();
    actions.reset(); // a fresh page load in the same tab: still a guest
    render(<SignedInRedirect />);

    await vi.waitFor(() => expect(renderHook(() => useIsGuest()).result.current).toBe(true));
    expect(replace).not.toHaveBeenCalled();
  });
});
