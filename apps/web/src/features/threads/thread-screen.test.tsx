import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderUI } from "@/test/render";
import { ThreadScreen } from "./thread-screen";

// The chat list is still on its way (as after a reload straight into a chat), or has arrived.
const chats = vi.hoisted(() => ({ loading: true }));
vi.mock("@/data/store", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/data/store")>()),
  useBotsLoading: () => chats.loading,
}));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

describe("ThreadScreen's details in a sheet, on a smaller screen", () => {
  it("Escape while rewording a lesson leaves the edit, and the next one closes the sheet", async () => {
    chats.loading = false;
    localStorage.setItem("botdesk.detailsPane.open", "false");
    vi.spyOn(window, "matchMedia").mockImplementation((query) => ({ matches: false, media: query, addEventListener: () => {}, removeEventListener: () => {} }) as unknown as MediaQueryList);
    const { user } = renderUI(<ThreadScreen threadId="t_sales" />);
    await user.click(screen.getByRole("button", { name: "Details" }));
    const sheet = within(await screen.findByRole("dialog", { name: /^Details for/ }));
    const reword = "Reword: Keep a first email under 90 words.";
    await user.click(await sheet.findByRole("button", { name: reword }));
    expect(sheet.getByRole("textbox", { name: "What the bot should do" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(sheet.getByRole("button", { name: reword })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: /^Details for/ })).not.toBeInTheDocument();
  });
});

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
