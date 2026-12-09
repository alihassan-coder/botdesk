import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { renderUI } from "@/test/render";
import { ProductTour } from "./product-tour";

/*
 * The product window is a picture to screen readers (aria-hidden), so its insides are found with
 * `hidden: true`; the tabs outside it are what a keyboard or screen reader uses.
 */
const windowEl = () => document.querySelector<HTMLElement>(".app-window")!;
const inWindow = () => within(windowEl());
const windowButton = (name: string | RegExp) => inWindow().getAllByRole("button", { name, hidden: true })[0];

afterEach(() => {
  vi.useRealTimers();
});

describe("ProductTour", () => {
  it("picks a screen with the tabs, by click or by arrow keys, and says what it shows", async () => {
    const { user } = renderUI(<ProductTour tone="onField" />);

    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((tab) => tab.textContent)).toEqual([
      "Ask your team",
      "Approve risky steps",
      "Run on a schedule",
      "Work in your apps",
      "Set each bot's limits",
    ]);
    expect(tabs[0]).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveTextContent(/The chat with Chief/);

    await user.click(screen.getByRole("tab", { name: "Work in your apps" }));
    expect(screen.getByRole("tabpanel")).toHaveTextContent(/Connect apps: Gmail is connected/);
    expect(inWindow().getByText("Official MCP servers")).toBeInTheDocument();

    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Set each bot's limits" })).toHaveFocus();
    expect(screen.getByRole("tab", { name: "Set each bot's limits" })).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Ask your team" })).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{End}");
    expect(screen.getByRole("tab", { name: "Set each bot's limits" })).toHaveFocus();
  });

  it("plays Chief's chat as it happens, ending with a new routine", () => {
    vi.useFakeTimers();
    renderUI(<ProductTour tone="onField" />);

    expect(inWindow().queryByText(/Created a routine/)).not.toBeInTheDocument();
    for (let i = 0; i < 12; i++) act(() => vi.advanceTimersByTime(1000));

    expect(inWindow().getByText(/Created a routine/)).toBeInTheDocument();
    expect(inWindow().getByText("Queue drafts in the sequencer")).toBeInTheDocument();
  });

  it("shows the finished chat at once when the visitor asks for less motion", () => {
    const matchMedia = window.matchMedia;
    window.matchMedia = (query: string) => ({ ...matchMedia(query), matches: query.includes("reduce") || query.includes("min-width") });
    onTestFinished(() => {
      window.matchMedia = matchMedia;
    });
    renderUI(<ProductTour tone="onField" />);

    expect(inWindow().getByText(/Created a routine/)).toBeInTheDocument();
  });

  it("sends a message to a bot, and the bot answers", async () => {
    const { user } = renderUI(<ProductTour tone="onField" />);

    await user.click(windowButton(/Talent Scout/));
    expect(inWindow().getByText(/3 intros written up in your voice/)).toBeInTheDocument();
    await user.type(inWindow().getByPlaceholderText("Message Talent Scout"), "Any news?{Enter}");

    expect(inWindow().getByText("Any news?")).toBeInTheDocument();
    expect(await inWindow().findByText(/I'll post here as soon as it's done/, undefined, { timeout: 3000 })).toBeInTheDocument();
  });

  it("approves, edits and denies requests, and the team reacts", async () => {
    const { user } = renderUI(<ProductTour tone="onField" />);
    await user.click(screen.getByRole("tab", { name: "Approve risky steps" }));

    expect(inWindow().getByText("Waiting · 3")).toBeInTheDocument();
    await user.click(windowButton("Approve"));
    expect(inWindow().getByText("Approved. Inbox Manager sent it.")).toBeInTheDocument();

    await user.click(windowButton("Take over"));
    expect(inWindow().getByText(/Bug Fixer is running the test again/)).toBeInTheDocument();
    expect(inWindow().getByText("Running the checkout test again")).toBeInTheDocument();
    expect(inWindow().getByText("1 reply waiting for you")).toBeInTheDocument();

    const initech = inWindow().getByText("Decline vendor demo (Initech)").closest(".rounded-2xl") as HTMLElement;
    await user.click(within(initech).getByRole("button", { name: "Deny", hidden: true }));
    expect(inWindow().getByText("Denied. Inbox Manager won't do it.")).toBeInTheDocument();
    expect(inWindow().getByText("Inbox at zero. Nothing waiting.")).toBeInTheDocument();

    await user.click(windowButton(/Decided/));
    expect(inWindow().getByText("Decline vendor demo (Initech)")).toBeInTheDocument();
    expect(inWindow().getByText("Denied by you · just now")).toBeInTheDocument();
  });

  it("switches a routine off, runs one now, and deletes one", async () => {
    const { user } = renderUI(<ProductTour tone="onField" />);
    await user.click(screen.getByRole("tab", { name: "Run on a schedule" }));

    expect(inWindow().getByText(/^3 of 3 running/)).toBeInTheDocument();
    await user.click(windowEl().querySelector<HTMLButtonElement>("button.rounded-full.h-5")!);
    expect(inWindow().getByText(/^2 of 3 running/)).toBeInTheDocument();

    await user.click(inWindow().getAllByRole("button", { name: "Run now", hidden: true })[1]);
    expect(inWindow().getByText("Running…")).toBeInTheDocument();
    expect(await inWindow().findByText("Last run worked · just now", undefined, { timeout: 3000 })).toBeInTheDocument();

    await user.click(windowButton("Delete"));
    expect(inWindow().queryByText("Overnight outbound")).not.toBeInTheDocument();
    expect(inWindow().getByText(/^2 of 2 running/)).toBeInTheDocument();
  });

  it("connects an app and a custom MCP server, and disconnects Gmail", async () => {
    const { user } = renderUI(<ProductTour tone="onField" />);
    await user.click(screen.getByRole("tab", { name: "Work in your apps" }));

    const calendar = inWindow().getByText("Google Calendar").closest(".rounded-2xl") as HTMLElement;
    await user.click(within(calendar).getByRole("button", { name: "Connect", hidden: true }));
    await waitFor(() => expect(inWindow().getAllByRole("button", { name: "Disconnect", hidden: true })).toHaveLength(2), { timeout: 3000 });

    await user.click(windowButton(/^Connect$/));
    await user.type(inWindow().getByPlaceholderText("https://mcp.example.com/mcp"), "https://mcp.acme.dev/mcp");
    await user.click(windowButton("Add"));
    expect(inWindow().getByText("mcp.acme.dev")).toBeInTheDocument();

    await user.click(windowButton("Disconnect"));
    expect(inWindow().getAllByRole("button", { name: "Disconnect", hidden: true })).toHaveLength(2);
    const gmail = inWindow().getByText("Gmail").closest(".rounded-2xl") as HTMLElement;
    expect(within(gmail).getByRole("button", { name: "Connect", hidden: true })).toBeInTheDocument();
  });

  it("shows Chief's details beside its chat, with tools and memories that can be removed", async () => {
    const { user } = renderUI(<ProductTour tone="onField" />);
    await user.click(screen.getByRole("tab", { name: "Set each bot's limits" }));

    expect(inWindow().getByText("$31.40 of $80.00")).toBeInTheDocument();
    await user.click(windowButton("Tools"));
    expect(inWindow().getByText("Send email")).toBeInTheDocument();
    await user.click(windowButton("Memory"));
    const memory = inWindow().getByText(/Thursdays after 2 PM/).closest("li") as HTMLElement;
    await user.click(within(memory).getByRole("button", { hidden: true }));
    expect(inWindow().queryByText(/Thursdays after 2 PM/)).not.toBeInTheDocument();
  });
});
