import { renderHook, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, useCurrentUser, useIsGuest } from "@/data/store";
import { DESKTOP_RELEASE } from "@/test/desktop-release";
import { renderUI } from "@/test/render";
import { AiPicker } from "./ai-picker";
import { LandingPage } from "./landing-page";
import { LINKS } from "./links";
import { TeamDesk } from "./team-desk";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));

beforeEach(() => push.mockClear());

describe("LandingPage", () => {
  it("says what BotDesk is, and every way in goes somewhere real", () => {
    renderUI(<LandingPage release={DESKTOP_RELEASE} />);

    const promise = "A team of AI bots that shows its work.";
    expect(screen.getByRole("heading", { level: 1, name: promise })).toBeInTheDocument();
    const hero = screen.getByRole("region", { name: promise });
    expect(within(hero).getByRole("button", { name: "Try the demo" })).toBeInTheDocument();
    expect(within(hero).getByRole("link", { name: "Create an account" })).toHaveAttribute("href", "/sign-up");

    const header = screen.getByRole("banner");
    expect(within(header).getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/sign-in");
    expect(within(header).getByRole("link", { name: "BotDesk on GitHub" })).toHaveAttribute("href", LINKS.github);
    expect(within(header).getByRole("link", { name: "Download" })).toHaveAttribute("href", "/downloads");
    for (const link of screen.getAllByRole("link")) expect(link.getAttribute("href")).toMatch(/^(\/|https:\/\/github\.com\/alihassan-coder\/botdesk)/);
  });

  it("opens on the finished job, with the real receipt and what it couldn't confirm", () => {
    renderUI(<LandingPage release={DESKTOP_RELEASE} />);
    const hero = screen.getByRole("region", { name: "A team of AI bots that shows its work." });

    expect(within(hero).getByText("Checked by GPT · 1 confirmed · 1 not confirmed")).toBeInTheDocument();
    expect(within(hero).getByText("GPT found that neither the invoice nor the agreement says so.")).toBeInTheDocument();
    expect(within(hero).getByText("Approved by you")).toBeInTheDocument();
  });

  it("closes with its own receipt, each confirmed line linking to the file that says so", () => {
    renderUI(<LandingPage release={DESKTOP_RELEASE} />);
    const close = screen.getByRole("region", { name: "This page shows its work, too." });

    expect(within(close).getByText("5 confirmed · 1 not confirmed · 1 can't be checked")).toBeInTheDocument();
    expect(within(close).getByRole("link", { name: "Free and open source" })).toHaveAttribute(
      "href",
      `${LINKS.github}/blob/main/docs/adr/0008-free-and-open-source.md`,
    );
    expect(within(close).getByRole("button", { name: "Try the demo" })).toBeInTheDocument();
  });

  it("Try the demo opens the demo team as a guest, then the app", async () => {
    const { user } = renderUI(<LandingPage release={DESKTOP_RELEASE} />);

    await user.click(screen.getAllByRole("button", { name: "Try the demo" })[0]);

    expect(renderHook(() => useIsGuest()).result.current).toBe(true);
    expect(push).toHaveBeenCalledWith("/home");
  });

  it("Try the demo takes someone already signed in on this device back to their own team", async () => {
    await actions.signUp({ name: "Sam Rivera", email: "sam@example.test", password: "test-password-not-real-1234" });
    actions.reset(); // a fresh page load: the session is saved, but not read yet
    const { user } = renderUI(<LandingPage release={DESKTOP_RELEASE} />);

    await user.click(screen.getAllByRole("button", { name: "Try the demo" })[0]);

    expect(renderHook(() => useIsGuest()).result.current).toBe(false);
    expect(renderHook(() => useCurrentUser()).result.current.name).toBe("Sam Rivera");
    expect(push).toHaveBeenCalledWith("/home");
  });
});

describe("TeamDesk", () => {
  it("puts the bot you name at the desk", async () => {
    const { user } = renderUI(<TeamDesk />);
    const name = screen.getByLabelText("Name one of your own");

    await user.clear(name);
    expect(screen.getByText("Your bot")).toBeInTheDocument();
    await user.type(name, "Pizza Orderer");
    expect(screen.getByText("Pizza Orderer")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Another name" }));
    expect(screen.getByText("Trip Planner")).toBeInTheDocument();
  });
});

describe("AiPicker", () => {
  it("says what to do, what it costs and when it works for the AI you have", async () => {
    const { user } = renderUI(<AiPicker release={DESKTOP_RELEASE} />);
    expect(screen.getByText(/^While that computer is on and the BotDesk app is open\. If it isn't, or your plan runs out, the work waits/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Every system, and how to install it" })).toHaveAttribute("href", "/downloads");

    await user.click(screen.getByRole("tab", { name: "An API key" }));
    expect(screen.getByText("Any time, also with your computer off.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Create an account" })).toHaveAttribute("href", "/sign-up");

    await user.click(screen.getByRole("tab", { name: "Nothing yet" }));
    expect(screen.getByRole("button", { name: "Try the demo" })).toBeInTheDocument();
  });
});
