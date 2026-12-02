import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions } from "@/data/store";
import { renderUI } from "@/test/render";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { QueuedNotice } from "./queued-notice";

/** Enough of the browser's EventSource for a chat to open. */
class QuietEventSource {
  addEventListener() {}
  close() {}
}

const run = (id: string, status: string, triggerMessageId: string) => ({
  id, botId: "b1", threadId: "t1", triggerMessageId, replyMessageId: null, status, stepsUsed: 0, maxSteps: 10, maxSeconds: 300,
  error: null, createdAt: "2026-12-02T09:00:00Z", startedAt: status === "queued" ? null : "2026-12-02T09:00:01Z", finishedAt: null,
});
const message = (id: string, text: string) => ({
  id, threadId: "t1", author: { type: "user", id: "u1" }, parts: [{ type: "text", text }], status: "complete", createdAt: "2026-12-02T09:00:00Z",
});

describe("a message waiting its turn", () => {
  const api = withFakeApi();

  beforeEach(async () => {
    vi.stubGlobal("EventSource", QuietEventSource);
    api.routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = {
      status: 200,
      body: { runs: [run("r1", "running", "m1"), run("r2", "queued", "m2")], lastEventId: 0, replayFrom: 0 },
    };
    api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [message("m1", "Draft the post"), message("m2", "Make it short")] };
    await signInOnApi();
    actions.openThread("t1");
  });

  it("says it's queued behind the bot's task, and Send now has the bot read it at its next step", async () => {
    api.routes["POST /api/v1/orgs/o1/runs/r2/send-now"] = { status: 200, body: run("r2", "queued", "m2") };
    const { user } = renderUI(<QueuedNotice messageId="m2" />);

    expect(await screen.findByText("Queued: Scout answers it after this task")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send now" }));

    expect(api.sent.map((s) => s.key)).toContain("POST /api/v1/orgs/o1/runs/r2/send-now");
    expect(await screen.findByText("Sent now: Scout reads it at its next step")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send now" })).not.toBeInTheDocument();
  });

  it("shows nothing for the message being answered", async () => {
    renderUI(<QueuedNotice messageId="m1" />);
    await screen.findByText("Queued: Scout answers it after this task").catch(() => undefined);
    expect(screen.queryByRole("button", { name: "Send now" })).not.toBeInTheDocument();
  });
});
