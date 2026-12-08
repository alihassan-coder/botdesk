import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { getStoreSnapshot as state } from "@/data/store";
import { renderUI } from "@/test/render";
import { HomeDashboard } from "./home-dashboard";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => "/home" }));

describe("Home on bigger screens (demo)", () => {
  it("greets you and shows your bots, what waits for you, and links to each chat", () => {
    renderUI(<HomeDashboard />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/(Good (morning|afternoon|evening)|Hello), \w+/);

    const bots = within(screen.getByRole("region", { name: "Your bots" }));
    const chief = state().bots.find((b) => b.name === "Chief")!;
    const chiefChat = state().threads.find((t) => t.kind === "dm" && t.botId === chief.id)!;
    expect(bots.getByRole("link", { name: /Chief/ })).toHaveAttribute("href", `/chat/${chiefChat.id}`);
    expect(bots.getAllByRole("listitem")).toHaveLength(state().bots.length);

    const pending = state().approvals.filter((a) => a.status === "pending");
    const waiting = within(screen.getByRole("region", { name: "Waiting for you" }));
    expect(waiting.getAllByRole("link").filter((l) => l.getAttribute("href")?.startsWith("/chat/"))).toHaveLength(Math.min(3, pending.length));
    expect(screen.getByRole("link", { name: `${pending.length} waiting for you` })).toHaveAttribute("href", "/approvals");
  });

  it("asking from home sends the message to that chat and opens it", async () => {
    const { user } = renderUI(<HomeDashboard />);
    const ask = within(screen.getByRole("form", { name: "Ask your team" }));
    await user.click(ask.getByRole("combobox", { name: "Who to ask" }));
    await user.click(await screen.findByRole("option", { name: "Chief" }));
    await user.type(ask.getByRole("textbox", { name: "Message Chief" }), "Plan my week{Enter}");

    const chief = state().bots.find((b) => b.name === "Chief")!;
    const chiefChat = state().threads.find((t) => t.kind === "dm" && t.botId === chief.id)!;
    const last = state().messages.filter((m) => m.threadId === chiefChat.id && m.author.type === "user").at(-1)!;
    expect(last.parts[0]).toEqual({ type: "text", text: "Plan my week" });
    expect(push).toHaveBeenCalledWith(`/chat/${chiefChat.id}`);
  });
});
