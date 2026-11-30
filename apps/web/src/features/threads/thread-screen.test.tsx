import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderUI } from "@/test/render";
import { ThreadScreen } from "./thread-screen";

// The chat list is still on its way (as after a reload straight into a chat), or has arrived.
const chats = vi.hoisted(() => ({ loading: true }));
vi.mock("@/data/store", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/data/store")>()),
  useBotsLoading: () => chats.loading,
}));

describe("ThreadScreen before its chat is known", () => {
  beforeEach(() => {
    chats.loading = true;
  });

  it("draws the chat's shape while the chat list loads, with the details pane as this browser keeps it", () => {
    localStorage.setItem("botdesk.detailsPane.width", "400");
    renderUI(<ThreadScreen threadId="t_later" />);
    const skeleton = screen.getByRole("status", { name: "Loading the chat" });
    expect(skeleton.querySelector<HTMLElement>("[style]")?.style.width).toBe("400px");
  });

  it("says the chat doesn't exist once the list has come without it", () => {
    chats.loading = false;
    renderUI(<ThreadScreen threadId="t_later" />);
    expect(screen.getByRole("heading", { name: "This chat doesn't exist" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the chat" })).not.toBeInTheDocument();
  });
});
