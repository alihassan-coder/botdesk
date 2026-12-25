import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Message, MessagePart, ToolCallPart } from "@/data/types";
import { renderUI } from "@/test/render";
import { MessageParts } from "./message-parts";

/** One message carrying every part type, so a missing or broken card shows up here. */
const everyPart: Message = {
  id: "m_test",
  threadId: "t_chief",
  author: { type: "bot", id: "b_chief" },
  createdAt: "2026-11-12T04:00:00Z",
  parts: [
    { type: "text", text: "Hello @sales" },
    { type: "reasoning", text: "Thinking it through.", durationSec: 3 },
    { type: "work-log", title: "Tonight's run", items: [{ label: "Inbox", detail: "12 flagged", done: true }, { label: "Draft", done: false, active: true }, { label: "Send", done: false }] },
    { type: "computer-task", title: "Queue drafts", app: "LinkedIn", status: "needs-takeover", stepCount: 4 },
    { type: "approval", approvalId: "a_1" },
    { type: "question", question: "Archive cold emails?", options: ["Yes", "No"] },
    { type: "routine-created", routineId: "r_1", name: "Overnight outbound" },
    { type: "file", fileId: "f_report", path: "chat/report.csv", contentType: "text/csv", sizeBytes: 18_204 },
    { type: "handoff", taskId: "task_1", fromBotId: "b_chief", toBotId: "b_sales", task: "Draft openers", status: "working" },
    { type: "helpers", id: "h1", helpers: [{ n: 0, lookingFor: "Xero: price", status: "done", pages: [{ title: "Pricing", url: "https://xero.example" }] }, { n: 1, lookingFor: "Sage: price", status: "done", pages: [] }] },
    { type: "tool-call", toolExecutionId: "x1", tool: "demo.send_email", status: "succeeded" },
    { type: "tool-call", toolExecutionId: "x2", tool: "demo.read_inbox", status: "failed", error: "The inbox didn't answer." },
    { type: "tool-call", toolExecutionId: "x3", tool: "gmail.send", status: "unknown", error: "Gmail didn't answer in time." },
  ],
};

describe("MessageParts", () => {
  it("renders every kind of card", () => {
    renderUI(<MessageParts message={everyPart} isOwn={false} />);

    // What the bot did: a tool we don't know stays in view, and so does what didn't work.
    expect(screen.getByText("Used Send email")).toBeInTheDocument();
    expect(screen.getByText("Couldn't use Read inbox")).toBeInTheDocument();
    // A send whose outcome is unknown stays in view: it says it may have happened.
    expect(screen.getByText("Tried to send an email. It may have been done")).toBeInTheDocument();
    expect(screen.getByText("Gmail didn't answer in time.")).toBeInTheDocument();

    expect(screen.getByRole("button", { name: "Read 1 page with 2 helpers" })).toBeInTheDocument(); // helpers
    expect(screen.getAllByText("@sales")).toHaveLength(2); // the text's highlighted mention, and the handoff card's handle
    expect(screen.getByText("Thought for 3s")).toBeInTheDocument(); // reasoning
    expect(screen.getByText("Tonight's run")).toBeInTheDocument(); // work log
    expect(screen.getByText("Inbox").closest("li")).toHaveTextContent("Done: Inbox");
    expect(screen.getByText("Send").closest("li")).toHaveTextContent("Not done yet: Send");
    expect(screen.getByRole("button", { name: "Take over" })).toBeInTheDocument(); // computer task
    expect(screen.getByText("Send reply to Vicky (Globex)")).toBeInTheDocument(); // approval
    expect(screen.getByText("Archive cold emails?")).toBeInTheDocument(); // question
    expect(screen.getByText("Overnight outbound")).toBeInTheDocument(); // routine created
    expect(screen.getByText("report.csv")).toBeInTheDocument(); // file
    expect(screen.getByText("CSV table · 18 KB")).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Chief handed a task to Sales Outbound" })).toHaveTextContent("Draft openers"); // handoff
  });

  it("marks the step of its plan a bot is on while it works", () => {
    renderUI(<MessageParts message={{ ...everyPart, status: "streaming" }} isOwn={false} />);
    expect(screen.getByText("Draft").closest("li")).toHaveTextContent("In progress: Draft");
    expect(screen.getByText("Inbox").closest("li")).toHaveTextContent("Done: Inbox");
  });

  it("opens the reasoning when you click it", async () => {
    const { user } = renderUI(<MessageParts message={everyPart} isOwn={false} />);
    expect(screen.queryByText("Thinking it through.")).not.toBeInTheDocument();
    await user.click(screen.getByText("Thought for 3s"));
    expect(screen.getByText("Thinking it through.")).toBeInTheDocument();
  });

  it("collapses a question to the chosen answer", async () => {
    const message: Message = { ...everyPart, id: "m13", parts: [{ type: "question", question: "Archive cold emails?", options: ["Yes", "No"] }] };
    const { user, rerender } = renderUI(<MessageParts message={message} isOwn={false} />);
    await user.click(screen.getByRole("button", { name: "No" }));

    // The store now holds the answer; render the updated message like the thread would.
    rerender(<MessageParts message={{ ...message, parts: [{ ...message.parts[0], answered: "No" } as Message["parts"][0]] }} isOwn={false} />);
    expect(screen.queryByRole("button", { name: "Yes" })).not.toBeInTheDocument();
    expect(screen.getByText("No")).toBeInTheDocument();
  });
});

const reply = (parts: MessagePart[], status: Message["status"] = "complete"): Message => ({ ...everyPart, id: "m_steps", parts, status });
const step = (id: string, tool: string, patch: Partial<ToolCallPart> = {}): ToolCallPart => ({ type: "tool-call", toolExecutionId: id, tool, status: "succeeded", ...patch });

describe("what a bot did", () => {
  it("one step is a line in plain words", () => {
    renderUI(<MessageParts message={reply([step("x1", "gmail.search", { args: { query: "invoices" } })])} isOwn={false} />);
    expect(screen.getByText("Searched the inbox for “invoices”")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("several in a row fold into one line that opens", async () => {
    const steps = [step("x1", "gmail.search", { args: { query: "invoices" } }), step("x2", "gmail.read_thread"), step("x3", "gmail.read_thread", { status: "failed", error: "Gmail was busy." })];
    const { user } = renderUI(<MessageParts message={reply([...steps, { type: "text", text: "Three are overdue." }])} isOwn={false} />);
    expect(screen.queryByText("Read an email")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Searched the inbox for “invoices” and 1 more step · 1 didn't work" }));
    expect(screen.getByText("Read an email")).toBeInTheDocument();
    expect(screen.getByText("Couldn't read an email")).toBeInTheDocument();
    expect(screen.getByText("Gmail was busy.")).toBeInTheDocument();
  });

  it("an email it sent stays in view between the steps that fold", () => {
    const steps = [step("x1", "gmail.search"), step("x2", "gmail.read_thread"), step("x3", "gmail.send"), step("x4", "gmail.search"), step("x5", "gmail.read_thread")];
    renderUI(<MessageParts message={reply(steps)} isOwn={false} />);
    expect(screen.getByText("Sent an email")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Searched the inbox and 1 more step" })).toHaveLength(2);
  });

  it("says what it's doing right now", () => {
    renderUI(<MessageParts message={reply([step("x1", "web.search"), step("x2", "web.read", { status: "running", args: { url: "https://example.com/a" } })], "streaming")} isOwn={false} />);
    expect(screen.getByRole("button", { name: "Reading example.com · step 2" })).toBeInTheDocument();
  });

  it("an approval between two steps keeps its place", () => {
    renderUI(<MessageParts message={reply([step("x1", "gmail.search"), { type: "approval", approvalId: "a_1" }, step("x2", "gmail.send")])} isOwn={false} />);
    expect(screen.getByText("Searched the inbox")).toBeInTheDocument();
    expect(screen.getByText("Sent an email")).toBeInTheDocument();
  });
});

describe("a bot's plan", () => {
  const plan = (...done: boolean[]): MessagePart => ({ type: "work-log", title: "Plan", items: done.map((d, i) => ({ label: `Step ${i + 1}`, done: d, active: !d && done.indexOf(false) === i })) });

  it("says how far it is and marks the step it's on", () => {
    renderUI(<MessageParts message={reply([plan(true, false, false)], "streaming")} isOwn={false} />);
    expect(screen.getByText("1 of 3 done")).toBeInTheDocument();
    expect(screen.getByText("Step 2").closest("li")).toHaveAttribute("aria-current", "step");
  });

  it("isn't still going once the reply is over", () => {
    renderUI(<MessageParts message={reply([plan(true, false, false)])} isOwn={false} />);
    expect(screen.getByText("Step 2").closest("li")).toHaveTextContent("Not done yet: Step 2");
  });

  it("folds into a line when every step is done", async () => {
    const { user } = renderUI(<MessageParts message={reply([plan(true, true)])} isOwn={false} />);
    expect(screen.queryByText("Step 1")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Plan: all 2 steps done" }));
    expect(screen.getByText("Step 1")).toBeInTheDocument();
  });
});
