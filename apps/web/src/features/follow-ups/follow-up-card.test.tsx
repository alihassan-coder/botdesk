import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { actions } from "@/data/store";
import { RoutinesScreen } from "@/features/routines/routines-screen";
import { MessageItem } from "@/features/threads/message-item";
import type { Message } from "@/data/types";
import { renderUI } from "@/test/render";

const said = (followUpId: string, threadId: string): Message => ({
  id: `m-${followUpId}`, threadId, author: { type: "bot", id: "b_inbox" }, createdAt: "2026-11-12T05:00:00Z", status: "complete",
  parts: [{ type: "follow-up", followUpId }, { type: "text", text: "I'll look again in three days." }],
});
const card = (title: string) => screen.findByRole("article", { name: `Follow-up: ${title}` });

describe("a follow-up's card", () => {
  beforeEach(async () => {
    actions.reset();
    await actions.loadFollowUps("t_inbox");
  });

  it("says what for and when, and what the bot will do then", async () => {
    renderUI(<MessageItem message={said("fu_vicky", "t_inbox")} isGroup={false} />);
    const shown = within(await card("Check whether Vicky Tan replied"));
    expect(shown.getByText(/^Comes back on \w+day at/)).toBeInTheDocument();
    expect(shown.queryByText(/draft a short, friendly reminder/)).not.toBeInTheDocument();
    await userEvent.click(shown.getByRole("button", { name: "What it will do" }));
    expect(shown.getByText(/draft a short, friendly reminder/)).toBeInTheDocument();
  });

  it("changes when it's cancelled, and offers nothing more", async () => {
    renderUI(<MessageItem message={said("fu_vicky", "t_inbox")} isGroup={false} />);
    const shown = within(await card("Check whether Vicky Tan replied"));
    await userEvent.click(shown.getByRole("button", { name: /^Cancel/ }));
    expect(await shown.findByText("Cancelled")).toBeInTheDocument();
    expect(shown.queryByRole("button", { name: /^(Cancel|Run now)/ })).not.toBeInTheDocument();
  });

  it("changes when it ran", async () => {
    renderUI(<MessageItem message={said("fu_vicky", "t_inbox")} isGroup={false} />);
    const shown = within(await card("Check whether Vicky Tan replied"));
    await userEvent.click(shown.getByRole("button", { name: /^Run now/ }));
    expect(await shown.findByText(/^Came back at/)).toBeInTheDocument();
  });

  it("only offers Run now to the person it's for", async () => {
    await actions.signIn("omar@acme.dev", "botdesk123");
    renderUI(<MessageItem message={said("fu_vicky", "t_inbox")} isGroup={false} />);
    const shown = within(await card("Check whether Vicky Tan replied"));
    expect(shown.queryByRole("button", { name: /^Run now/ })).not.toBeInTheDocument();
    expect(shown.getByRole("button", { name: /^Cancel/ })).toBeInTheDocument();
  });

  it("a system message can hold it: one whose bot said nothing where it set it", async () => {
    const notice: Message = { ...said("fu_vicky", "t_inbox"), author: { type: "system", id: "system" }, parts: [{ type: "text", text: "Follow-up: Check" }, { type: "follow-up", followUpId: "fu_vicky" }] };
    renderUI(<MessageItem message={notice} isGroup={false} />);
    expect(await card("Check whether Vicky Tan replied")).toBeInTheDocument();
    expect(screen.queryByText("Follow-up: Check")).not.toBeInTheDocument();
  });

  it("the Routines page lists the waiting ones, soonest first, each with its bot and its chat", async () => {
    renderUI(<RoutinesScreen />);
    const list = within(await screen.findByRole("region", { name: "Follow-ups" }));
    expect(list.getAllByRole("article").map((each) => each.getAttribute("aria-label"))).toEqual([
      "Follow-up: Watch Brightline's price for two users",
      "Follow-up: Check whether Vicky Tan replied",
    ]);
    expect(list.getByText(/^Inbox Manager comes back/)).toBeInTheDocument();
    expect(list.getByText(/^Looked 3 times, nothing new/)).toBeInTheDocument();
    expect(list.getByRole("link", { name: "Open chat: Check whether Vicky Tan replied" })).toHaveAttribute("href", "/chat/t_inbox");
  });
});
