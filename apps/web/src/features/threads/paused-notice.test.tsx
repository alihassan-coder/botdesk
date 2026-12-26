import { act, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import { stir } from "@/lib/quiet";
import { apiMe, signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { PausedNotice } from "./paused-notice";
import { ThreadHeader } from "./thread-header";

/** Enough of the browser's EventSource for a chat to open. */
class QuietEventSource {
  addEventListener() {}
  close() {}
}

const HEALTH = "GET /api/v1/health/worker";
const run = (id: string, status: string) => ({
  id, botId: "b1", threadId: "t1", triggerMessageId: "m1", replyMessageId: null, status, stepsUsed: 0, maxSteps: 10, maxSeconds: 300,
  error: null, createdAt: "2026-12-02T09:00:00Z", startedAt: status === "queued" ? null : "2026-12-02T09:00:01Z", finishedAt: null,
});

describe("a message no worker picks up", () => {
  const api = withFakeApi();
  const checks = () => api.sent.filter((s) => s.key === HEALTH).length;

  beforeEach(() => vi.stubGlobal("EventSource", QuietEventSource));
  afterEach(() => vi.useRealTimers());

  async function openChatWith(...runs: ReturnType<typeof run>[]) {
    api.routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs, lastEventId: 0, replayFrom: 0 } };
    api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = {
      status: 200,
      body: [{ id: "m1", threadId: "t1", author: { type: "user", id: "u1" }, parts: [{ type: "text", text: "Hi" }], status: "complete", createdAt: "2026-12-02T09:00:00Z" }],
    };
    await signInOnApi();
    actions.openThread("t1");
    await vi.waitFor(() => expect(state().runs).toHaveLength(runs.length));
    vi.useFakeTimers();
    const chat = state().threads.find((t) => t.id === "t1")!;
    renderUI(
      <>
        <ThreadHeader thread={chat} onToggleDetails={() => {}} />
        <PausedNotice threadId="t1" />
      </>,
    );
  }
  const pass = (seconds: number) => act(() => vi.advanceTimersByTimeAsync(seconds * 1000));

  it("says bots are paused once a reply hasn't started for a while and the worker has stopped", async () => {
    api.routes[HEALTH] = { status: 503, body: { detail: "No worker is taking jobs.", code: "worker_stopped" } };
    await openChatWith(run("r1", "queued"));

    await pass(5);
    expect(checks()).toBe(0); // a reply normally starts at once: don't ask, don't alarm
    await pass(15);
    expect(screen.getByRole("status")).toHaveTextContent("Bots are paused right now");
    expect(screen.getByRole("status")).toHaveTextContent("Your message is saved");
  });

  it("goes away when the worker is back", async () => {
    api.routes[HEALTH] = { status: 503, body: { detail: "No worker is taking jobs.", code: "worker_stopped" } };
    await openChatWith(run("r1", "queued"));
    await pass(20);
    expect(screen.getByRole("status")).toBeInTheDocument();

    api.routes[HEALTH] = { status: 200, body: { status: "ok" } };
    await pass(60);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("doesn't blame the worker when the check itself fails", async () => {
    api.routes[HEALTH] = { status: 503, body: { detail: "Bad gateway" } };
    await openChatWith(run("r1", "queued"));
    await pass(20);
    expect(checks()).toBe(1);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("says so too when the worker stopped halfway through a reply, with your next message behind it", async () => {
    api.routes[HEALTH] = { status: 503, body: { detail: "No worker is taking jobs.", code: "worker_stopped" } };
    await openChatWith(run("r1", "running"), run("r2", "queued")); // only a worker can move r1 on
    await pass(20);
    expect(screen.getByRole("status")).toHaveTextContent("Bots are paused right now");
  });

  it("says nothing when the worker is fine and your message just waits its turn", async () => {
    api.routes[HEALTH] = { status: 200, body: { status: "ok" } };
    await openChatWith(run("r1", "running"), run("r2", "queued"));
    await pass(120);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  describe("on a server whose worker sleeps", () => {
    beforeEach(() => {
      api.routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...apiMe, workerSleeps: true } };
      api.routes[HEALTH] = { status: 200, body: { status: "ok" } };
    });

    it("says that the bot is waking up, until its reply starts", async () => {
      await openChatWith(run("r1", "queued"));
      await pass(1);
      expect(screen.queryByText("Waking up…")).not.toBeInTheDocument(); // an awake one takes it before that
      await pass(1);
      expect(screen.getByRole("status", { name: /is waking up$/ })).toBeInTheDocument();
      expect(screen.getAllByText("Waking up…")).toHaveLength(2); // in the chat, and at the bot's name
      await pass(30);
      expect(screen.queryByText("Bots are paused right now")).not.toBeInTheDocument();
      expect(screen.getAllByText("Waking up…")).toHaveLength(2);
    });

    it("says that bots are paused when it couldn't be woken", async () => {
      api.routes[HEALTH] = { status: 503, body: { detail: "No worker is taking jobs.", code: "worker_stopped" } };
      await openChatWith(run("r1", "queued"));
      await pass(20);
      expect(screen.getByRole("status")).toHaveTextContent("Bots are paused right now");
    });

    it("stops asking once nobody was there and nothing was heard for long", async () => {
      await openChatWith(run("r1", "queued"));
      stir();
      await pass(20 * 60);
      expect(checks()).toBe(20);
      await pass(60 * 60);
      expect(checks()).toBe(20);
    });

    it("says nothing of it while a reply is being written", async () => {
      await openChatWith(run("r1", "running"), run("r2", "queued"));
      await pass(10);
      expect(screen.queryByText("Waking up…")).not.toBeInTheDocument();
    });
  });

  it("doesn't ask when every reply has started", async () => {
    await openChatWith(run("r1", "running"));
    await pass(120);
    expect(checks()).toBe(0);
  });
});
