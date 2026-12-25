import { act, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state, useThreadMessages } from "@/data/store";
import { FakeEventSource } from "@/test/fake-event-source";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { MessageItem } from "./message-item";

/* A task longer than one run may be: the bot goes on by itself, and the chat says so (ADR 0054). */

const api = withFakeApi();
const emit = (kind: string, data: unknown) => act(() => FakeEventSource.last!.emit(kind, { runId: "r1", data }));

function Chat() {
  return useThreadMessages("t1").map((message) => <MessageItem key={message.id} message={message} isGroup={false} />);
}

beforeEach(async () => {
  vi.stubGlobal("EventSource", FakeEventSource);
  api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [] };
  api.routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [], lastEventId: 0, replayFrom: 0 } };
  await signInOnApi();
  actions.openThread("t1");
  await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
});

describe("a bot that goes on by itself", () => {
  it("says which round it is in while it works, with nothing to press", async () => {
    renderUI(<Chat />);
    emit("run_started", { botId: "b1" });
    expect(screen.queryByText(/Still working/)).not.toBeInTheDocument();
    emit("run_round", { round: 2, of: 4 });
    expect(screen.getByText("Still working: round 2 of 4")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Continue/ })).not.toBeInTheDocument();

    emit("message_delta", { messageId: "m1", botId: "b1", text: "Six hotels compared." });
    expect(screen.getByText("Still working: round 2 of 4")).toBeInTheDocument();
    emit("run_finished", { status: "succeeded" });
    expect(screen.queryByText(/Still working/)).not.toBeInTheDocument();
  });
});
