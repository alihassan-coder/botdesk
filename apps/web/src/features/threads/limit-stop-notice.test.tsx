import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { getStoreSnapshot as state } from "@/data/store";
import type { Message } from "@/data/types";
import { renderUI } from "@/test/render";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { CONTINUE, LimitStopNotice, stoppedAtLimit } from "./limit-stop-notice";
import { MessageItem } from "./message-item";

const stopped = (threadId: string, botId: string, errorCode?: Message["errorCode"]): Message => ({
  id: `m-${threadId}`, threadId, author: { type: "bot", id: botId }, parts: [{ type: "text", text: "Half done" }],
  status: "error", error: "This run reached its limit of 25 model steps.", errorCode, createdAt: "2026-11-27T10:00:00Z",
});

describe("a reply stopped at its limit", () => {
  it("is known by its code, or by its words after a reload; other failures aren't", () => {
    const sales = state().threads.find((t) => t.id === "t_sales")!;
    expect(stoppedAtLimit(stopped(sales.id, sales.botId!, "limit"))).toBe(true);
    expect(stoppedAtLimit(stopped(sales.id, sales.botId!))).toBe(true);
    expect(stoppedAtLimit({ ...stopped(sales.id, sales.botId!), error: "This run reached its time limit of 15 minutes." })).toBe(true);
    expect(stoppedAtLimit({ ...stopped(sales.id, sales.botId!), error: "The model didn't answer." })).toBe(false);
  });

  it("a whole reply that stopped there offers Continue too, but not while it's going on", () => {
    const sales = state().threads.find((t) => t.id === "t_sales")!;
    const answered: Message = { ...stopped(sales.id, sales.botId!, "limit"), status: "complete" };
    expect(stoppedAtLimit({ ...answered, status: "streaming" })).toBe(false);
    renderUI(<MessageItem message={answered} isGroup={false} />);
    expect(screen.getByText("Half done")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue" })).toBeInTheDocument();
  });

  it("offers no Continue once something it did was undone, and says why", () => {
    const why = "Something this bot did was undone, so it can't just go on. Tell it what to do now.";
    const sales = state().threads.find((t) => t.id === "t_sales")!;
    renderUI(<LimitStopNotice message={{ ...stopped(sales.id, sales.botId!, "limit"), cantContinue: why }} />);
    expect(screen.getByText(why)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Continue" })).not.toBeInTheDocument();
  });

  it("is a quiet line once the chat has moved on", () => {
    const { messages } = state();
    const earlier = messages.find((m, i) => m.author.type === "bot" && messages.some((later, j) => j > i && later.threadId === m.threadId))!;
    renderUI(<LimitStopNotice message={{ ...stopped(earlier.threadId, earlier.author.id, "limit"), id: earlier.id }} />);
    expect(screen.getByText("Stopped at its limit")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Continue" })).not.toBeInTheDocument();
  });

  it("Continue asks the bot to carry on", async () => {
    const sales = state().threads.find((t) => t.id === "t_sales")!;
    const { user } = renderUI(<LimitStopNotice message={stopped(sales.id, sales.botId!, "limit")} />);
    expect(screen.getByText(/stopped at its limit/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Continue" }));
    const last = state().messages.filter((m) => m.threadId === sales.id && m.author.type === "user").at(-1)!;
    expect(last.parts[0]).toEqual({ type: "text", text: CONTINUE });
  });

  it("in a group, Continue names the bot so it's the one that carries on", async () => {
    const group = state().threads.find((t) => t.kind === "group")!;
    const bot = state().bots.find((b) => group.participants.some((p) => p.type === "bot" && p.id === b.id))!;
    const { user } = renderUI(<LimitStopNotice message={stopped(group.id, bot.id, "limit")} />);
    await user.click(screen.getByRole("button", { name: "Continue" }));
    const last = state().messages.filter((m) => m.threadId === group.id && m.author.type === "user").at(-1)!;
    expect(last.parts[0]).toEqual({ type: "text", text: `@${bot.handle} ${CONTINUE}` });
  });
});

describe("Continue on the API", () => {
  const api = withFakeApi();

  it("is only for the person who asked", async () => {
    await signInOnApi();
    renderUI(<LimitStopNotice message={{ ...stopped("t1", "b1", "limit"), stoppedRunId: "r9", requesterId: "u2" }} />);
    expect(screen.getByRole("status")).toHaveTextContent("Someone else asked for this, so only they can continue it.");
    expect(screen.queryByRole("button", { name: "Continue" })).not.toBeInTheDocument();
  });

  it("picks the stopped run up where it stopped, and isn't offered while that run is going", async () => {
    await signInOnApi();
    // As the server gives it after a reload: whole, and still saying it stopped there.
    const reply: Message = { ...stopped("t1", "b1", "limit"), status: "complete", stoppedRunId: "r9" };
    api.routes["POST /api/v1/orgs/o1/runs/r9/continue"] = { status: 200, body: { id: "r9", status: "queued" } };
    const { user } = renderUI(<LimitStopNotice message={reply} />);
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(api.sent.map((s) => s.key)).toContain("POST /api/v1/orgs/o1/runs/r9/continue");
    expect(api.sent.some((s) => s.key === "POST /api/v1/orgs/o1/threads/t1/messages")).toBe(false);
    expect(screen.queryByRole("button", { name: "Continue" })).not.toBeInTheDocument();
  });

  it("sends a message when that run can't go on: the chat moved on, or it broke off after an earlier Continue", async () => {
    await signInOnApi();
    const reply: Message = { ...stopped("t1", "b1", "limit"), stoppedRunId: "r10" };
    const { user } = renderUI(<LimitStopNotice message={reply} />);
    api.routes["POST /api/v1/orgs/o1/runs/r10/continue"] = { status: 409, body: { detail: "The chat has moved on.", code: "send_instead" } };
    api.routes["POST /api/v1/orgs/o1/threads/t1/messages"] = {
      status: 201,
      body: { id: "m9", threadId: "t1", author: { type: "user", id: "u1" }, parts: [{ type: "text", text: CONTINUE }], status: "complete", createdAt: "2026-11-27T10:01:00Z" },
    };
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(api.sent.at(-1)).toMatchObject({ key: "POST /api/v1/orgs/o1/threads/t1/messages", body: expect.objectContaining({ text: CONTINUE }) });
  });

  it("pressed twice on a slow connection, asks once", async () => {
    await signInOnApi();
    let answer = () => {};
    api.routes["POST /api/v1/orgs/o1/runs/r11/continue"] = {
      status: 409, body: { detail: "The chat has moved on.", code: "send_instead" }, wait: new Promise<void>((done) => (answer = done)),
    };
    const { user } = renderUI(<LimitStopNotice message={{ ...stopped("t1", "b1", "limit"), stoppedRunId: "r11" }} />);
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByRole("button", { name: /Continue/ })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /Continue/ }));
    answer();
    await waitFor(() => expect(api.sent.some((s) => s.key === "POST /api/v1/orgs/o1/threads/t1/messages")).toBe(true));
    expect(api.sent.filter((s) => s.key === "POST /api/v1/orgs/o1/runs/r11/continue")).toHaveLength(1);
  });
});
