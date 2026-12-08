import { renderHook, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, useCurrentUser, useIsGuest } from "@/data/store";
import { renderUI } from "@/test/render";
import { ApprovalDemo } from "./approval-demo";
import { LandingPage } from "./landing-page";
import { LINKS } from "./links";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));

beforeEach(() => push.mockClear());

describe("LandingPage", () => {
  it("says what BotDesk is, and every way in goes somewhere real", () => {
    renderUI(<LandingPage />);

    expect(screen.getByRole("heading", { level: 1, name: "Your mind, multiplied." })).toBeInTheDocument();
    const hero = screen.getByRole("region", { name: "Your mind, multiplied." });
    expect(within(hero).getByRole("button", { name: "Try the demo" })).toBeInTheDocument();
    expect(within(hero).getByRole("link", { name: "Get started" })).toHaveAttribute("href", "/sign-up");

    const header = screen.getByRole("banner");
    expect(within(header).getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/sign-in");
    expect(within(header).getByRole("link", { name: "BotDesk on GitHub" })).toHaveAttribute("href", LINKS.github);
    expect(screen.getByRole("link", { name: "Read the self-hosting guide" })).toHaveAttribute("href", LINKS.selfHosting);
    for (const link of screen.getAllByRole("link")) expect(link.getAttribute("href")).toMatch(/^(\/|https:\/\/github\.com\/alihassan-coder\/botdesk)/);
  });

  it("Try the demo opens the demo team as a guest, then the app", async () => {
    const { user } = renderUI(<LandingPage />);

    await user.click(screen.getAllByRole("button", { name: "Try the demo" })[0]);

    expect(renderHook(() => useIsGuest()).result.current).toBe(true);
    expect(push).toHaveBeenCalledWith("/");
  });

  it("Try the demo takes someone already signed in on this device back to their own team", async () => {
    await actions.signUp({ name: "Sam Rivera", email: "sam@example.test", password: "test-password-not-real-1234" });
    actions.reset(); // a fresh page load: the session is saved, but not read yet
    const { user } = renderUI(<LandingPage />);

    await user.click(screen.getAllByRole("button", { name: "Try the demo" })[0]);

    expect(renderHook(() => useIsGuest()).result.current).toBe(false);
    expect(renderHook(() => useCurrentUser()).result.current.name).toBe("Sam Rivera");
    expect(push).toHaveBeenCalledWith("/");
  });
});

describe("ApprovalDemo", () => {
  it("lets you change the email, approve your version, and ask again", async () => {
    const { user } = renderUI(<ApprovalDemo />);

    await user.click(screen.getByRole("button", { name: "Edit" }));
    const body = screen.getByLabelText("Body");
    expect(body).toHaveFocus();
    await user.clear(body);
    await user.type(body, "Hi Vicky, Thursday works.");
    await user.click(screen.getByRole("button", { name: "Approve edited version" }));

    expect(screen.getByText("Edited and approved by you. Inbox Manager sent your version.")).toHaveFocus();
    expect(screen.getByText("Hi Vicky, Thursday works.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Ask again" }));
    expect(screen.getByRole("button", { name: "Approve" })).toHaveFocus();
  });

  it("says no and sends nothing", async () => {
    const { user } = renderUI(<ApprovalDemo />);
    await user.click(screen.getByRole("button", { name: "Deny" }));
    expect(screen.getByText("Denied by you. Nothing was sent.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });
});
