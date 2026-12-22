import { screen, waitFor, within } from "@testing-library/react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state, useThreadMessages } from "@/data/store";
import type { Message } from "@/data/types";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { FakeEventSource } from "@/test/fake-event-source";
import { renderUI } from "@/test/render";
import { MessageItem } from "./message-item";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const reply = (patch: Partial<Message>): Message => ({
  id: "m1", threadId: "t_sales", author: { type: "bot", id: "b_sales" }, parts: [], status: "error", createdAt: "2026-12-01T10:00:00Z", ...patch,
});

describe("a reply that didn't finish", () => {
  it("says what happened and how to go on, without shouting", () => {
    renderUI(<MessageItem message={reply({ error: "The provider had a problem." })} isGroup={false} />);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    const notice = screen.getByRole("status");
    expect(notice).toHaveTextContent("Sales Outbound couldn't finish this reply");
    expect(notice).toHaveTextContent("The provider had a problem.");
    expect(within(notice).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("sends people where the fix is", () => {
    const { rerender } = renderUI(<MessageItem message={reply({ errorCode: "no_model" })} isGroup={false} />);
    expect(screen.getByRole("link", { name: "Add a key" })).toHaveAttribute("href", "/settings/models");
    rerender(<MessageItem message={reply({ errorCode: "local_agent_unavailable" })} isGroup={false} />);
    expect(screen.getByRole("link", { name: "Open Local agents" })).toHaveAttribute("href", "/settings/local-agents");
  });

  it("is a quiet line once the chat has moved on", () => {
    renderUI(<MessageItem message={reply({ error: "The provider had a problem." })} isGroup={false} movedOn />);
    expect(screen.getByText("This reply didn't finish. The provider had a problem.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("stopped, keeps what was written and offers to try again", () => {
    renderUI(<MessageItem message={reply({ errorCode: "stopped", parts: [{ type: "text", text: "Half an answer" }] })} isGroup={false} />);
    expect(screen.getByText("Half an answer")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Stopped before it finished.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("a message of yours that wasn't sent can be sent again", async () => {
    const mine = reply({ id: "local-1", author: { type: "user", id: state().currentUserId }, parts: [{ type: "text", text: "Send this please" }], error: "Not sent. You're offline." });
    const { user } = renderUI(<MessageItem message={mine} isGroup={false} />);
    await user.click(screen.getByRole("button", { name: "Send again" }));
    expect(state().messages.some((m) => m.threadId === "t_sales" && m.parts.some((p) => p.type === "text" && p.text === "Send this please"))).toBe(true);
  });
});

describe("trying again on the API", () => {
  const api = withFakeApi();
  beforeEach(() => void vi.stubGlobal("EventSource", FakeEventSource));
  const failed = { id: "r1", botId: "b1", threadId: "t1", triggerMessageId: "q1", replyMessageId: null, status: "failed", stepsUsed: 1, maxSteps: 25, maxSeconds: 900, error: "The provider had a problem.", errorCode: null, createdAt: "2026-12-01T10:00:00Z", startedAt: "2026-12-01T10:00:01Z", finishedAt: "2026-12-01T10:00:05Z" };
  const question = { id: "q1", threadId: "t1", author: { type: "user", id: "u1" }, parts: [{ type: "text", text: "What's new?" }], status: "complete", createdAt: "2026-12-01T10:00:00Z" };

  function Chat() {
    return useThreadMessages("t1").map((m) => <MessageItem key={m.id} message={m} isGroup={false} dmBotId="b1" />);
  }

  async function openChat() {
    api.routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [], unanswered: [failed], lastEventId: 5, replayFrom: 5 } };
    api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [question] };
    await signInOnApi();
    const close = actions.openThread("t1");
    await waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
    return close;
  }

  it("a chat opened later still shows what wasn't answered, and answers it without sending it twice", async () => {
    const close = await openChat();
    const { user } = renderUI(<Chat />);
    expect(screen.getByText("The provider had a problem.")).toBeInTheDocument();

    api.routes["POST /api/v1/orgs/o1/runs/r1/retry"] = { status: 200, body: { ...failed, status: "queued" } };
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("status", { name: "Scout is thinking" })).toBeInTheDocument();
    expect(screen.queryByText("The provider had a problem.")).not.toBeInTheDocument();
    expect(api.sent.some((s) => s.key === "POST /api/v1/orgs/o1/threads/t1/messages")).toBe(false);
    close();
  });

  it("sends the message again when the chat moved on elsewhere", async () => {
    const close = await openChat();
    const { user } = renderUI(<Chat />);
    api.routes["POST /api/v1/orgs/o1/runs/r1/retry"] = { status: 409, body: { detail: "The chat has moved on.", code: "send_instead" } };
    api.routes["GET /api/v1/orgs/o1/runs/r1"] = { status: 200, body: failed };
    api.routes["POST /api/v1/orgs/o1/threads/t1/messages"] = { status: 201, body: { ...question, id: "q2", runIds: [] } };
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.sent.at(-1)).toMatchObject({ key: "POST /api/v1/orgs/o1/threads/t1/messages", body: { text: "What's new?" } }));
    close();
  });

  it("never sends another message in its place: one this run wasn't answering, or that you didn't write", async () => {
    const close = await openChat();
    const { user } = renderUI(<Chat />);
    api.routes["POST /api/v1/orgs/o1/runs/r1/retry"] = { status: 409, body: { detail: "The chat has moved on.", code: "send_instead" } };
    api.routes["GET /api/v1/orgs/o1/runs/r1"] = { status: 200, body: { ...failed, triggerMessageId: "a-routine's" } };
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(toast.error).toHaveBeenLastCalledWith(expect.stringMatching(/^Ask again in the chat/)));
    expect(api.sent.some((s) => s.key === "POST /api/v1/orgs/o1/threads/t1/messages")).toBe(false);
    close();
  });

  it("says what was already done instead of doing it twice", async () => {
    const close = await openChat();
    const { user } = renderUI(<Chat />);
    api.routes["POST /api/v1/orgs/o1/runs/r1/retry"] = { status: 409, body: { detail: "It already sent an email. Say in the chat what's left to do." } };
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(toast.error).toHaveBeenLastCalledWith("It already sent an email. Say in the chat what's left to do."));
    expect(api.sent.some((s) => s.key === "POST /api/v1/orgs/o1/threads/t1/messages")).toBe(false);
    close();
  });

  it("is only for the person who asked: anyone else reads why there's no button", async () => {
    await signInOnApi();
    renderUI(<MessageItem message={reply({ threadId: "t1", author: { type: "bot", id: "b1" }, error: "The provider had a problem.", requesterId: "u2" })} isGroup={false} dmBotId="b1" />);
    expect(screen.getByRole("status")).toHaveTextContent("asked for this, so only they can try it again.");
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });
});
