import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { getStoreSnapshot } from "@/data/store";
import type { Thread } from "@/data/types";
import { renderUI } from "@/test/render";
import { MessageList } from "./message-list";

// Every chat's newest page is on its way (on the API; the demo store has its messages already).
vi.mock("@/data/store", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/data/store")>()),
  useThreadLoad: () => ({ status: "loading", hasOlder: false }),
}));

const newChat: Thread = {
  id: "t_new", kind: "dm", title: "Scout", participants: [],
  lastMessageAt: "2026-11-30T08:00:00Z", lastMessagePreview: "", unread: 0,
};

describe("MessageList while messages load", () => {
  it("shows bubbles where the first messages will be, not the empty chat", () => {
    renderUI(<MessageList thread={newChat} />);
    expect(screen.getByRole("status", { name: "Loading messages" })).toBeInTheDocument();
    expect(screen.queryByText(/No messages yet/)).not.toBeInTheDocument();
  });

  it("keeps the messages it has on screen while newer ones load", () => {
    const thread = getStoreSnapshot().threads.find((t) => t.id === "t_chief")!;
    const { container } = renderUI(<MessageList thread={thread} />);
    expect(screen.queryByRole("status", { name: "Loading messages" })).not.toBeInTheDocument();
    expect(container.querySelectorAll("[data-slot=message-scroller-item]").length).toBeGreaterThan(0);
  });
});
