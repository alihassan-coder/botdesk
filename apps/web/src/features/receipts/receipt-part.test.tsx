import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { actions } from "@/data/store";
import type { Message, ReceiptPart as ReceiptPartData, ReceiptRow } from "@/data/types";
import { renderUI } from "@/test/render";
import { ReceiptPart } from "./receipt-part";

const row = (state: ReceiptRow["state"], patch: Partial<ReceiptRow> = {}): ReceiptRow => ({
  state, title: "Email sent to Sara", detail: "BotDesk found it in Gmail's Sent folder.", link: null, by: "botdesk", count: 1, ask: null, ...patch,
});
const GPT = { name: "GPT", model: "GPT-6.2 Sol", company: "OpenAI", sameCompany: false };
const receipt = (rows: ReceiptRow[], patch: Partial<ReceiptPartData> = {}): ReceiptPartData => ({
  type: "receipt", checker: GPT, note: null, disagreement: false, rows, ...patch,
});
const message: Message = { id: "m1", threadId: "t_chief", author: { type: "bot", id: "b_chief" }, parts: [], createdAt: "2026-12-22T10:00:00Z" };
const show = (part: ReceiptPartData) => renderUI(<ReceiptPart part={part} message={message} />);

describe("ReceiptPart", () => {
  afterEach(() => vi.restoreAllMocks());

  it("is one closed line when all is well, and opens to how BotDesk knows", async () => {
    const { user } = show(receipt([row("confirmed"), row("confirmed", { title: "File saved", count: 4 }), row("unchecked", { title: "Message posted" })]));
    const line = screen.getByRole("button", { name: "Checked by GPT · 5 confirmed · 1 can't be checked" });
    expect(line).toHaveAttribute("aria-expanded", "false");
    await user.click(line);
    expect(screen.getByText("Email sent to Sara")).toHaveTextContent("Confirmed: Email sent to Sara");
    expect(screen.getAllByText("BotDesk found it in Gmail's Sent folder.")).toHaveLength(3);
  });

  it.each([
    ["something isn't confirmed", receipt([row("not_confirmed", { title: "Due date" })])],
    ["something wasn't done", receipt([row("not_done", { title: "Send an email to Sara", detail: "It failed: no such address." })])],
    ["a disagreement stays", receipt([row("confirmed")], { disagreement: true })],
  ])("starts open when %s", (_, part) => {
    show(part);
    expect(screen.getByRole("button", { name: /^Checked by GPT/ })).toHaveAttribute("aria-expanded", "true");
  });

  it("says when the checker is from the same company, and when nobody checked", () => {
    const { rerender } = show(receipt([row("confirmed")], { checker: { ...GPT, name: "Claude", company: "Anthropic", sameCompany: true } }));
    expect(screen.getByText("Checked by another Claude model · 1 confirmed")).toBeInTheDocument();
    rerender(<ReceiptPart part={receipt([], { checker: null, note: "GPT was asked to check this, but it took too long." })} message={message} />);
    expect(screen.getByText("Not checked by another AI")).toBeInTheDocument();
    rerender(<ReceiptPart part={receipt([row("confirmed")], { checker: null })} message={message} />);
    expect(screen.getByText("1 confirmed")).toBeInTheDocument();
  });

  it("asks a local agent to fix a finding with an ordinary message, once", async () => {
    const send = vi.spyOn(actions, "sendMessage").mockImplementation(() => undefined);
    const { user } = show(receipt([row("not_confirmed", { title: "Total", ask: "Please fix this: the total is wrong." })]));
    await user.click(screen.getByRole("button", { name: "Ask @chief to fix it" }));
    expect(send).toHaveBeenCalledExactlyOnceWith("t_chief", "@chief Please fix this: the total is wrong.");
    expect(screen.getByRole("button", { name: "Asked @chief" })).toBeDisabled();
  });

  it("says plainly what wasn't done, and shows words from outside as text", () => {
    const { container } = show(receipt([row("not_done", { title: "Send an email to Sara", detail: "It failed: <img src=x onerror=alert(1)>." })], { checker: null }));
    expect(screen.getByRole("button", { name: "1 not done" })).toBeInTheDocument();
    expect(screen.getByText("Send an email to Sara")).toHaveTextContent("Not done: Send an email to Sara");
    expect(screen.getByText("It failed: <img src=x onerror=alert(1)>.")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });

  it("only links to a safe address", () => {
    show(receipt([row("not_confirmed", { title: "A", link: "https://acme.dev/x" }), row("not_confirmed", { title: "B", link: "javascript:alert(1)" })]));
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["https://acme.dev/x"]);
  });
});
