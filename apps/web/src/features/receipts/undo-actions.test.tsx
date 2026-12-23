import { screen, waitFor } from "@testing-library/react";
import { toast } from "sonner";
import { afterEach, describe, expect, it, vi } from "vitest";
import { actions } from "@/data/store";
import type { Message, ReceiptPart as ReceiptPartData, ReceiptRow } from "@/data/types";
import { renderUI } from "@/test/render";
import { ReceiptPart } from "./receipt-part";

const ALI = { id: "u_ali", name: "Ali" };
const row = (patch: Partial<ReceiptRow> = {}): ReceiptRow => ({
  state: "confirmed", title: "Draft saved for Sara", detail: "BotDesk found it in Gmail's Drafts.", link: "https://mail.google.com/x", by: "botdesk", count: 1, ask: null, undo: { actionIds: ["a"] }, ...patch,
});
const message: Message = { id: "m1", threadId: "t_chief", author: { type: "bot", id: "b_chief" }, parts: [], createdAt: "2026-12-22T10:00:00Z" };
const show = async (rows: ReceiptRow[]) => {
  const part: ReceiptPartData = { type: "receipt", checker: null, note: null, disagreement: false, rows };
  const { user } = renderUI(<ReceiptPart part={part} message={message} />);
  const line = screen.getAllByRole("button")[0];
  if (line.getAttribute("aria-expanded") === "false") await user.click(line);
  return { user, line };
};

describe("Undo on a receipt", () => {
  afterEach(() => vi.restoreAllMocks());

  it("undoes the row's actions with one click and says what came of it", async () => {
    const undo = vi.spyOn(actions, "undo").mockResolvedValue({ ok: true, answer: { by: ALI, at: "2026-12-23T11:40:00Z", results: [{ actionId: "a", state: "undone", detail: null }] } });
    const said = vi.spyOn(toast, "success");
    const { user } = await show([row()]);
    await user.click(screen.getByRole("button", { name: "Undo: Draft saved for Sara" }));
    expect(undo).toHaveBeenCalledExactlyOnceWith(["a"]);
    await waitFor(() => expect(said).toHaveBeenCalledWith("Undone"));
  });

  it("says why when it wasn't allowed or changed since", async () => {
    const undo = vi.spyOn(actions, "undo").mockResolvedValueOnce({ ok: false, error: "Only Sara decides about Sara's own account." });
    const said = vi.spyOn(toast, "error");
    const { user } = await show([row()]);
    const button = screen.getByRole("button", { name: "Undo: Draft saved for Sara" });
    await user.click(button);
    await waitFor(() => expect(said).toHaveBeenLastCalledWith("Only Sara decides about Sara's own account."));
    undo.mockResolvedValueOnce({ ok: true, answer: { by: ALI, at: "2026-12-23T11:40:00Z", results: [{ actionId: "a", state: "kept", detail: "This draft was edited since, so it stays." }] } });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    await waitFor(() => expect(said).toHaveBeenLastCalledWith("This draft was edited since, so it stays."));
  });

  it("asks first when a file the bot made would go away, and can be told no", async () => {
    const undo = vi.spyOn(actions, "undo").mockResolvedValue({ ok: true, answer: { by: ALI, at: "2026-12-23T11:40:00Z", results: [{ actionId: "a", state: "undone", detail: null }] } });
    const { user } = await show([row({ title: "File saved: report.md", undo: { actionIds: ["a"], removes: ["reports/report.md"] } })]);
    const button = screen.getByRole("button", { name: "Undo: File saved: report.md" });
    await user.click(button);
    expect(screen.getByRole("alertdialog", { name: "Remove report.md?" })).toHaveTextContent("Nobody can open it after that.");
    await user.click(screen.getByRole("button", { name: "Keep it" }));
    expect(undo).not.toHaveBeenCalled();
    await user.click(button);
    await user.click(screen.getByRole("button", { name: "Remove" }));
    expect(undo).toHaveBeenCalledExactlyOnceWith(["a"]);
  });

  it("gives the keyboard's place to the sentence that takes the button's", async () => {
    vi.spyOn(actions, "undo").mockResolvedValue({ ok: true, answer: { by: ALI, at: "2026-12-23T11:40:00Z", results: [{ actionId: "a", state: "undone", detail: null }] } });
    // As after the store changed the receipt: the button is gone, its sentence is there.
    const { user } = await show([row({ undone: { count: 0, by: ALI, at: "2026-12-23T11:40:00Z", detail: "Undone just now." } })]);
    expect(screen.getByText("Undone just now.")).not.toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Undo: Draft saved for Sara" }));
    await waitFor(() => expect(screen.getByText("Undone just now.")).toHaveFocus());
  });

  it("names how many a row stands for, and has no button when nothing can be undone", async () => {
    await show([row({ count: 5, undo: { actionIds: ["a", "b", "c"] } }), row({ title: "Email sent to Sara", undo: null })]);
    expect(screen.getByRole("button", { name: "Undo all 3: Draft saved for Sara" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Undo/ })).toHaveLength(1);
  });

  it("shows what's gone as undone: by whom, no link, not counted as confirmed any more", async () => {
    const { line } = await show([row({ undo: null, undone: { count: 1, by: ALI, at: "2026-12-23T11:40:00Z", detail: null } }), row({ title: "File saved", count: 2, undo: null })]);
    expect(line).toHaveTextContent("2 confirmed · 1 undone");
    expect(screen.getByText("Draft saved for Sara")).toHaveTextContent("Undone: Draft saved for Sara");
    expect(screen.queryByRole("link", { name: "Draft saved for Sara" })).toBeNull();
    expect(screen.getByText(/^Undone by Ali/)).toBeInTheDocument();
  });

  it("says when a part stays, and why", async () => {
    await show([
      row({ count: 14, undo: null, undone: { count: 12, by: ALI, at: "2026-12-23T11:40:00Z", detail: "2 of 14 stay: they changed since." } }),
      row({ title: "Notes", undo: null, undone: { count: 0, by: ALI, at: "2026-12-23T11:40:00Z", detail: "This draft was edited since, so it stays." } }),
    ]);
    expect(screen.getByText(/^12 of 14 undone by Ali/)).toHaveTextContent("2 of 14 stay: they changed since.");
    expect(screen.getByText("This draft was edited since, so it stays.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Notes" })).toBeInTheDocument();
  });
});
