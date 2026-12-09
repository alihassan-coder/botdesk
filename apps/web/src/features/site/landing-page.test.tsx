import { renderHook, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, useCurrentUser, useIsGuest } from "@/data/store";
import { DESKTOP_RELEASE } from "@/test/desktop-release";
import { renderUI } from "@/test/render";
import { ApprovalDemo } from "./approval-demo";
import { AppsBand } from "./apps-band";
import { LandingPage } from "./landing-page";
import { LINKS } from "./links";
import { MakerSection } from "./maker-section";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));

beforeEach(() => push.mockClear());

describe("LandingPage", () => {
  it("says what BotDesk is, and every way in goes somewhere real", () => {
    renderUI(<LandingPage release={DESKTOP_RELEASE} />);

    expect(screen.getByRole("heading", { level: 1, name: "Your mind, multiplied." })).toBeInTheDocument();
    const hero = screen.getByRole("region", { name: "Your mind, multiplied." });
    expect(within(hero).getByRole("button", { name: "Try the demo" })).toBeInTheDocument();
    expect(within(hero).getByRole("link", { name: "Get started" })).toHaveAttribute("href", "/sign-up");

    const header = screen.getByRole("banner");
    expect(within(header).getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/sign-in");
    expect(within(header).getByRole("link", { name: "BotDesk on GitHub" })).toHaveAttribute("href", LINKS.github);
    expect(within(header).getByRole("link", { name: "Download" })).toHaveAttribute("href", "/downloads");
    const desktop = screen.getByRole("region", { name: "Your whole team, on your desktop." });
    expect(within(desktop).getByRole("link", { name: "Every system, and how to install it" })).toHaveAttribute("href", "/downloads");
    expect(screen.getByRole("link", { name: "Read the self-hosting guide" })).toHaveAttribute("href", LINKS.selfHosting);
    for (const link of screen.getAllByRole("link")) expect(link.getAttribute("href")).toMatch(/^(\/|https:\/\/github\.com\/alihassan-coder\/botdesk)/);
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

describe("MakerSection", () => {
  it("shows the bot you name, in the status you pick, as the app would", async () => {
    const { user } = renderUI(<MakerSection />);

    const name = screen.getByLabelText("Name");
    await user.clear(name);
    await user.type(name, "Pizza Orderer");
    await user.click(screen.getByRole("radio", { name: "Working" }));

    expect(screen.getByRole("img", { name: "Pizza Orderer, working" })).toBeInTheDocument();
    expect(screen.getByText("Working on 3 tasks")).toBeInTheDocument();

    await user.clear(name);
    expect(screen.getByRole("img", { name: "Your bot, working" })).toBeInTheDocument();
  });
});

describe("AppsBand", () => {
  it("says what a bot can do in the app you pick", async () => {
    const { user } = renderUI(<AppsBand />);

    expect(screen.getByRole("button", { name: "Gmail" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Notion" }));

    expect(screen.getByRole("button", { name: "Notion" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Gmail" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText("Search, read and edit pages and databases.")).toBeInTheDocument();
  });
});
