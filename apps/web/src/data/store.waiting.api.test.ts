import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state, LEFT_CHAT_CHECK_MS, WAITING_CHAT_CHECK_MS } from "@/data/store";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { FakeEventSource } from "@/test/fake-event-source";

/* A wait lasts hours (ADR 0040), so most people leave the chat meanwhile: what the store knows then. */

const api = withFakeApi();
const RUNS = "GET /api/v1/orgs/o1/threads/t1/runs?active=true";
const PAGE = "GET /api/v1/orgs/o1/threads/t1/messages?limit=50";

const asked = {
  id: "m1", threadId: "t1", author: { type: "user", id: "u1" }, parts: [{ type: "text", text: "Find five more" }], status: "complete", createdAt: "2026-11-12T08:59:00Z",
};
const answer = { ...asked, id: "m2", author: { type: "bot", id: "b1" }, parts: [{ type: "text", text: "Here are five." }], createdAt: "2026-11-12T14:05:00Z" };
const turn = { id: "lt1", state: "working", desktopId: "d1", desktopName: "Ali's PC", agent: "claude-code", agentName: "Claude Code", model: "sonnet", detail: null };
const limited = { ...turn, state: "waiting_limit", waitingReason: "limit", resumeAt: "2026-11-12T14:01:00Z" };
const run = (localTurn: Record<string, unknown>) => ({
  id: "r1", botId: "b1", threadId: "t1", triggerMessageId: "m1", replyMessageId: null, status: "waiting_desktop", stepsUsed: 1, maxSteps: 10, maxSeconds: 300,
  error: null, createdAt: "2026-11-12T09:00:00Z", startedAt: "2026-11-12T09:00:01Z", finishedAt: null, localTurn,
});
const listed = (...runs: unknown[]) => (api.routes[RUNS] = { status: 200, body: { runs, lastEventId: 5, replayFrom: 5 } });
const checks = () => api.sent.filter((r) => r.key === RUNS).length;
const openChat = async () => {
  const close = actions.openThread("t1");
  await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
  return close;
};

/** You asked, the plan's limit was reached at 11:00, and you went to do something else. */
async function leaveWhileItWaits() {
  const close = await openChat();
  FakeEventSource.last!.emit("local_turn_updated", { runId: "r1", createdAt: "2026-11-12T11:00:00Z", data: { runId: "r1", botId: "b1", turn: limited } });
  listed(run(limited));
  vi.useFakeTimers({ toFake: ["setTimeout", "setInterval", "clearTimeout", "clearInterval", "Date"] });
  close();
}
const waitedNote = () => state().messages.find((m) => m.id === "m2")?.waited;

beforeEach(async () => {
  vi.stubGlobal("EventSource", FakeEventSource);
  api.routes[PAGE] = { status: 200, body: [asked] };
  listed(run(turn));
  await signInOnApi();
});

describe("a chat you left while its bot waits", () => {
  it("is asked about once a minute, not every few seconds", async () => {
    await leaveWhileItWaits();
    const before = checks();
    await vi.advanceTimersByTimeAsync(WAITING_CHAT_CHECK_MS);
    expect(checks() - before).toBeLessThanOrEqual(2);
    expect(state().bots[0]).toMatchObject({ status: "sleeping", statusText: "Waiting for your Claude limit" });

    listed(run(turn)); // it carries on: now it's a matter of moments again
    await vi.advanceTimersByTimeAsync(WAITING_CHAT_CHECK_MS);
    const working = checks();
    await vi.advanceTimersByTimeAsync(LEFT_CHAT_CHECK_MS * 3);
    expect(checks() - working).toBe(3);
  });

  it("seen to carry on, its answer says how long it waited: until the reset", async () => {
    await leaveWhileItWaits();
    listed(run(turn));
    await vi.advanceTimersByTimeAsync(WAITING_CHAT_CHECK_MS);
    listed();
    await vi.advanceTimersByTimeAsync(LEFT_CHAT_CHECK_MS);
    vi.useRealTimers();
    api.routes[PAGE] = { status: 200, body: [asked, answer] };
    await openChat();
    expect(waitedNote()).toMatchObject({ waits: [{ reason: "limit" }], ms: 181 * 60_000, requesterId: "u1" });
  });

  it("finished unseen, its answer still says that it waited, without a time nobody knows", async () => {
    await leaveWhileItWaits();
    listed();
    vi.useRealTimers();
    api.routes[PAGE] = { status: 200, body: [asked, answer, { ...answer, id: "m3" }] };
    const close = await openChat();
    expect(waitedNote()?.waits).toHaveLength(1);
    expect(waitedNote()?.ms).toBeUndefined();
    expect(state().messages.find((m) => m.id === "m3")?.waited).toBeUndefined();

    // The API's page doesn't say it, so it's kept when the chat loads again.
    close();
    await openChat();
    expect(waitedNote()?.waits).toHaveLength(1);
  });
});
