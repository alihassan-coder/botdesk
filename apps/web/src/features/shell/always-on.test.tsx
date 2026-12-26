import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { FakeEventSource } from "@/test/fake-event-source";
import { renderUI } from "@/test/render";
import { PausedNotice } from "@/features/threads/paused-notice";
import { useApprovalsPolling } from "./use-approvals-polling";
import { useChatListPolling } from "./use-chat-list-polling";

/*
 * A page on a server whose worker is always there, untouched on a second screen: it goes on as if somebody watched.
 * Only a server that sleeps lets its pages go quiet (`quiet-shell.test.tsx`, ADR 0061). The numbers are those of the
 * web app before there were servers that sleep: this file ran on it unchanged.
 */

const PENDING = "GET /api/v1/orgs/o1/approvals?status=pending";
const CHATS = "GET /api/v1/orgs/o1/threads";
const HEALTH = "GET /api/v1/health/worker";
const TEN_MINUTES = 10 * 60_000;

const message = (id: string, text: string, author = "b1", createdAt = "2026-11-12T09:00:00Z") => ({
  id, threadId: "t1", author: { type: author === "b1" ? "bot" : "user", id: author }, parts: [{ type: "text", text }], status: "complete", createdAt,
});
const run = (id: string, status: string) => ({
  id, botId: "b1", threadId: "t1", triggerMessageId: "m1", replyMessageId: null, status, stepsUsed: 1, maxSteps: 10, maxSeconds: 300,
  error: null, createdAt: "2026-11-12T09:00:00Z", startedAt: status === "queued" ? null : "2026-11-12T09:00:01Z", finishedAt: null,
});

describe("ten minutes that nobody touches the page", () => {
  const api = withFakeApi();
  const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
  const texts = () => state().messages.filter((m) => m.threadId === "t1").map((m) => (m.parts[0]?.type === "text" ? m.parts[0].text : ""));
  /** How often each thing was asked. */
  const calls = () => api.sent.reduce<Record<string, number>>((all, { key }) => ({ ...all, [key]: (all[key] ?? 0) + 1 }), {});
  /** Something happens in the chat: the page hears it only while it follows. */
  function happens(kind: string, event: Record<string, unknown>) {
    expect(FakeEventSource.last!.closed).toBe(false);
    act(() => FakeEventSource.last!.emit(kind, event));
  }

  let close = () => {};
  async function leaveOpen(...runs: ReturnType<typeof run>[]) {
    api.routes[PENDING] = { status: 200, body: [] };
    api.routes[HEALTH] = { status: 200, body: { status: "ok" } };
    api.routes["GET /api/v1/orgs/o1/approvals?status=all&threadId=t1"] = { status: 200, body: [] };
    api.routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs, lastEventId: 0, replayFrom: 0 } };
    api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [message("m1", "Hi Scout", "u1")] };
    await signInOnApi();
    vi.useFakeTimers({ toFake: ["setTimeout", "setInterval", "clearTimeout", "clearInterval", "Date"] });
    window.dispatchEvent(new Event("pointermove")); // the last touch
    close = actions.openThread("t1");
    await pass(0);
    expect(state().threadLoads.t1?.status).toBe("ready");
    renderHook(() => {
      useApprovalsPolling();
      useChatListPolling();
    });
    renderUI(<PausedNotice threadId="t1" />);
    await pass(0);
    api.sent.length = 0;
    await pass(TEN_MINUTES);
  }

  beforeEach(() => vi.stubGlobal("EventSource", FakeEventSource));
  afterEach(async () => {
    close();
    vi.useRealTimers();
    await actions.signOut();
  });

  it("are asked like any others, and a teammate's message shows", async () => {
    await leaveOpen();
    expect(calls()).toEqual({ [PENDING]: 30, [CHATS]: 30 });
    happens("message_saved", { data: { message: message("m2", "Lunch at one?", "u2") } });
    expect(texts()).toEqual(["Hi Scout", "Lunch at one?"]);
  });

  it("aren't the end of a message that waits its turn: its answer shows", async () => {
    await leaveOpen(run("r1", "running"), run("r2", "queued"));
    expect(calls()).toEqual({ [PENDING]: 30, [CHATS]: 30, [HEALTH]: 10 });
    happens("message_saved", { runId: "r2", data: { message: message("m2", "Here you are.", "b1", "2026-11-12T09:12:00Z") } });
    expect(texts()).toEqual(["Hi Scout", "Here you are."]);
  });

  it("make no difference while a message waits for its bot alone", async () => {
    await leaveOpen(run("r1", "queued"));
    expect(calls()).toEqual({ [PENDING]: 30, [CHATS]: 30, [HEALTH]: 10 });
    happens("run_started", { runId: "r1", data: { botId: "b1" } });
    expect(state().runs).toMatchObject([{ id: "r1", botId: "b1" }]);
  });
});
