import { act, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state, useChatActivity } from "@/data/store";
import { FakeEventSource } from "@/test/fake-event-source";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import { LocalTurnChip } from "./local-turn-chip";
import { MessageItem } from "./message-item";

/* While a run waits for a member's desktop (ADR 0033), the chat shows where the work is happening. */

const api = withFakeApi();

const turn = (patch: Record<string, unknown> = {}) => ({
  id: "lt1", state: "queued", desktopId: "d1", desktopName: "Ali's PC", agent: "claude-code", agentName: "Claude Code", model: "sonnet",
  detail: null, ...patch,
});
const localTurn = (patch: Record<string, unknown>, at = new Date().toISOString()) =>
  act(() => FakeEventSource.last!.emit("local_turn_updated", { runId: "r1", createdAt: at, data: { runId: "r1", botId: "b1", turn: turn(patch) } }));

function Activity() {
  const activity = useChatActivity("t1");
  return <p data-testid="activity">{activity ?? "idle"}</p>;
}

beforeEach(async () => {
  vi.stubGlobal("EventSource", FakeEventSource);
  api.routes["GET /api/v1/orgs/o1/threads/t1/messages?limit=50"] = { status: 200, body: [] };
  api.routes["GET /api/v1/orgs/o1/threads/t1/runs?active=true"] = { status: 200, body: { runs: [], lastEventId: 0, replayFrom: 0 } };
  await signInOnApi();
  actions.openThread("t1");
  await vi.waitFor(() => expect(state().threadLoads.t1?.status).toBe("ready"));
});

describe("the chat's local turn chip", () => {
  it("waits for the computer, then works there with a clock and the tool's last status", async () => {
    renderUI(
      <>
        <LocalTurnChip messageId="typing-r1" />
        <Activity />
      </>,
    );
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    localTurn({ state: "queued" }, new Date(Date.now() - 12_000).toISOString());
    expect(screen.getByRole("status", { name: "Waiting for Ali's PC" })).toHaveTextContent(/Waiting for Ali's PC… · 0:1\d/);
    expect(screen.getByTestId("activity")).toHaveTextContent("working");

    localTurn({ state: "working", detail: "Editing src/app.ts" }, new Date(Date.now() - 72_000).toISOString());
    const chip = screen.getByRole("status", { name: "Working in Claude Code on Ali's PC" });
    expect(chip).toHaveTextContent(/Working in Claude Code on Ali's PC · 1:1\d/);
    expect(chip).toHaveTextContent("Editing src/app.ts");
    expect(chip.querySelector("[data-agent-logo]")).toHaveAttribute("data-agent-logo", "claude-code");

    localTurn({ state: "succeeded" });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("joining mid-turn, the clock runs from the server's start time, and there's no clock without one", () => {
    renderUI(<LocalTurnChip messageId="typing-r1" />);
    localTurn({ state: "working", detail: "Reading files", startedAt: new Date(Date.now() - 125_000).toISOString() });
    expect(screen.getByRole("status")).toHaveTextContent(/on Ali's PC · 2:0\d/);

    localTurn({ id: "lt2", state: "working", detail: "Reading files" });
    expect(screen.getByRole("status")).toHaveTextContent("Working in Claude Code on Ali's PC");
    expect(screen.getByRole("status")).not.toHaveTextContent(/\d:\d\d/);
  });

  it("shows under the bot's reply while it thinks", () => {
    localTurn({ state: "queued" });
    const reply = state().messages.find((m) => m.id === "typing-r1");
    expect(reply?.status).toBe("streaming");
    renderUI(<MessageItem message={reply!} isGroup={false} dmBotId="b1" />);
    expect(screen.getByRole("status", { name: "Scout is thinking" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Waiting for Ali's PC" })).toBeInTheDocument();
  });
});
