import { act, fireEvent, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state, useThreadMessages } from "@/data/store";
import { MessageItem } from "@/features/threads/message-item";
import { apiDm, apiMe, signInOnApi, withFakeApi } from "@/test/fake-api";
import { FakeEventSource } from "@/test/fake-event-source";
import { renderUI } from "@/test/render";
import { BotWaits } from "./bot-waits";

/* A reply whose local turn waits (ADR 0040), as the chat shows it, against the contract's API. */

const api = withFakeApi();
const HOUR = 3_600_000;
const inMs = (ms: number) => new Date(Date.now() + ms).toISOString();
const RUNS = "/api/v1/orgs/o1/runs/r1/local-turn";

const turn = (patch: Record<string, unknown> = {}) => ({
  id: "lt1", state: "working", desktopId: "d1", desktopName: "Ali's PC", agent: "claude-code", agentName: "Claude Code", model: "sonnet",
  detail: null, ...patch,
});
const limited = (patch: Record<string, unknown> = {}) => turn({ state: "waiting_limit", waitingReason: "limit", resumeAt: inMs(2 * HOUR), ...patch });
const emit = (kind: string, event: Record<string, unknown>) =>
  act(() => FakeEventSource.last!.emit(kind, { runId: "r1", createdAt: new Date().toISOString(), ...event }));
const update = (t: ReturnType<typeof turn>, createdAt?: string) =>
  emit("local_turn_updated", { ...(createdAt ? { createdAt } : {}), data: { runId: "r1", botId: "b1", turn: t } });

const message = (id: string, text: string, author: Record<string, string>) => ({
  id, threadId: "t1", author, parts: [{ type: "text", text }], status: "complete", createdAt: "2026-11-12T08:59:00Z",
});
const run = (patch: Record<string, unknown> = {}) => ({
  id: "r1", botId: "b1", threadId: "t1", triggerMessageId: "m1", replyMessageId: null, status: "waiting_desktop", stepsUsed: 1, maxSteps: 10, maxSeconds: 300,
  error: null, createdAt: "2026-11-12T09:00:00Z", startedAt: "2026-11-12T09:00:01Z", finishedAt: null, ...patch,
});

function Chat({ threadId = "t1" }: { threadId?: string }) {
  return useThreadMessages(threadId).map((m) => <MessageItem key={m.id} message={m} isGroup={false} dmBotId="b1" />);
}

/** Opens a chat where `asker` asked and the run's local turn is as the list says. */
async function openChat({ asker = "u1", runs = [run({ localTurn: turn() })], messages = [message("m1", "Find five more", { type: "user", id: asker })], threadId = "t1" } = {}) {
  api.routes[`GET /api/v1/orgs/o1/threads/${threadId}/messages?limit=50`] = { status: 200, body: messages };
  api.routes[`GET /api/v1/orgs/o1/threads/${threadId}/runs?active=true`] = { status: 200, body: { runs, lastEventId: 0, replayFrom: 0 } };
  actions.openThread(threadId);
  await vi.waitFor(() => expect(state().threadLoads[threadId]?.status).toBe("ready"));
}

beforeEach(async () => {
  vi.stubGlobal("EventSource", FakeEventSource);
  const sara = { id: "u2", name: "Sara Khan", email: "sara@example.com", handle: "sara", role: "member" };
  api.routes["GET /api/v1/orgs/o1/members"] = { status: 200, body: [{ ...apiMe.user, role: "owner" }, sara] };
  api.routes["GET /api/v1/orgs/o1/threads"] = { status: 200, body: [apiDm, { ...apiDm, id: "t2" }] };
  api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [] } };
  await signInOnApi();
});

describe("a reply whose local turn waits", () => {
  it("shows the wait instead of the working line, then gives way to it again, and the finished answer says it waited", async () => {
    await openChat();
    renderUI(<Chat />);
    expect(screen.getByRole("status", { name: "Scout is thinking" })).toBeInTheDocument();

    update(limited(), inMs(-130 * 60_000));
    expect(screen.getByText(/^Your Claude limit resets (tomorrow )?at /)).toBeInTheDocument();
    expect(screen.getByText("What it did so far is kept.")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Scout is thinking" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Working in Claude Code/)).not.toBeInTheDocument();
    expect(state().bots[0]).toMatchObject({ status: "sleeping", statusText: "Waiting for your Claude limit" });

    update(turn({ detail: "Writing" }));
    expect(screen.queryByText(/Claude limit/)).not.toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Working in Claude Code on Ali's PC" })).toBeInTheDocument();

    update(turn({ state: "succeeded" }));
    emit("message_saved", { data: { message: { ...message("m2", "Here are five.", { type: "bot", id: "b1" }), createdAt: inMs(0) } } });
    emit("run_finished", { data: { status: "succeeded" } });
    expect(screen.getByText("Waited 2 h 10 min for your Claude limit")).toBeInTheDocument();
    expect(state().bots[0].status).toBe("idle");
  });

  it("the plan's current step rests while the bot waits, and goes on with it", async () => {
    await openChat();
    renderUI(<Chat />);
    const plan = { type: "work-log", title: "Plan", items: [{ label: "Search", done: false, active: true }] };
    emit("plan_updated", { data: { messageId: "m2", botId: "b1", part: plan } });
    expect(screen.getByText("Search").closest("li")).toHaveAttribute("aria-current", "step");
    update(limited());
    expect(screen.getByText("Search").closest("li")).not.toHaveAttribute("aria-current");
    update(turn());
    expect(screen.getByText("Search").closest("li")).toHaveAttribute("aria-current", "step");
  });

  it("opened again the next day, it still says what it waits for, with how far it got", async () => {
    const plan = [{ step: "Read", status: "done" }, { step: "Write", status: "pending" }];
    await openChat({ runs: [run({ localTurn: limited({ resumeAt: inMs(-20 * HOUR), plan }) })] });
    renderUI(<Chat />);
    expect(screen.getByText(/^Your Claude limit reset .*at /)).toBeInTheDocument();
    expect(screen.getByText(/@scout hasn't started again yet\./)).toBeInTheDocument();
    expect(screen.getByText("1 of 2 steps done and kept.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Plan" })).toBeInTheDocument();
  });

  it("when the reset passes with the page open the words follow, but a screen reader hears of the wait once", async () => {
    await openChat();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"] });
    renderUI(<Chat />);
    update(limited({ resumeAt: inMs(60_000 + 45_000) }));
    const said = () => screen.getAllByRole("status").map((el) => el.textContent).join("");
    expect(said()).toBe(""); // the empty region first, so its words are noticed

    act(() => void vi.advanceTimersByTime(1_000));
    expect(said()).toMatch(/^Your Claude limit resets (tomorrow )?at .* @scout carries on then\. What it did so far is kept\.$/);
    act(() => void vi.advanceTimersByTime(60_000));
    expect(screen.getByText("Your Claude limit has reset.")).toBeInTheDocument();
    expect(screen.getByText(/carries on in a moment/)).toBeInTheDocument();
    expect(said()).toBe("");
  });

  it("Use another model offers what's connected, and hands the work over for this task", async () => {
    api.routes["GET /api/v1/desktops"] = {
      status: 200,
      body: {
        desktops: [{
          id: "d1", name: "Ali's PC", platform: "win32", appVersion: "0.2.0", online: true, lastSeenAt: null, createdAt: "2026-12-18T09:58:00Z", tokenHint: "x9Qa",
          agents: [{ id: "codex", name: "Codex", status: "ready", version: "1", detail: null, models: [{ id: "default", name: "Default" }], efforts: [] }],
        }],
      },
    };
    api.routes[`POST ${RUNS}/switch`] = { status: 200, body: {} };
    await openChat();
    const { user } = renderUI(<Chat />);
    update(limited());
    await user.click(screen.getByRole("button", { name: "Use another model" }));

    expect(await screen.findByRole("menu")).toHaveTextContent("Just for this task.");
    await user.click(await screen.findByRole("menuitem", { name: /Codex/ }));
    await vi.waitFor(() => expect(api.sent.find((r) => r.key === `POST ${RUNS}/switch`)?.body).toEqual({ modelId: "desktop:codex/default" }));
    expect(screen.getByRole("button", { name: /Use another model/ })).toBeDisabled(); // until the work moves on

    update(turn({ state: "queued", agent: "codex", agentName: "Codex" }));
    expect(screen.queryByRole("button", { name: /Use another model/ })).not.toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Waiting for Ali's PC" })).toBeInTheDocument();
  });

  it("someone else's plan: you see the wait and may stop it, but not spend their plans", async () => {
    await openChat({ asker: "u2" });
    renderUI(<Chat />);
    update(limited());
    expect(screen.getByText(/^Sara's Claude limit resets /)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Use another model" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop Scout" })).toBeEnabled();

    update(limited({ waitingReason: "ask" }));
    expect(screen.getByText(/Sara decides if @scout carries on\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Carry on" })).not.toBeInTheDocument();
  });

  it("after three limits it asks: Carry on answers, and the line goes back to waiting", async () => {
    api.routes[`POST ${RUNS}/carry-on`] = { status: 200, body: {} };
    await openChat();
    const { user } = renderUI(<Chat />);
    update(limited({ waitingReason: "ask" }));
    expect(screen.getByText("This has used your Claude limit 3 times.")).toBeInTheDocument();
    expect(state().bots[0]).toMatchObject({ status: "waiting-approval", statusText: "Asks if it may carry on" });

    await user.click(screen.getByRole("button", { name: "Carry on" }));
    expect(api.sent.map((r) => r.key)).toContain(`POST ${RUNS}/carry-on`);
    update(limited());
    expect(screen.getByText(/^Your Claude limit resets /)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use another model" })).toBeEnabled();
  });

  it("parked for your answer, it leads to the card", async () => {
    await openChat();
    const { user } = renderUI(<Chat />);
    emit("approval_requested", {
      data: {
        approval: {
          id: "a1", runId: "r1", threadId: "t1", botId: "b1", tool: "desktop.run_command", title: "Run a command", summary: "", args: {}, argsSchema: null, preview: [],
          riskClass: "write-external", reason: "", tainted: false, status: "pending", finalArgs: null, connectionId: null, decidedBy: null, decidedAt: null,
          expiresAt: inMs(48 * HOUR), createdAt: inMs(0), desktop: { id: "d1", name: "Ali's PC", agent: "claude-code", agentName: "Claude Code" },
        },
      },
    });
    update(turn({ state: "parked", waitingReason: "approval" }));
    expect(screen.getByText("Waiting for your answer.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Use another model" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "See what it asks" }));
    expect(screen.getByRole("group", { name: "Approval: Run a command" })).toHaveFocus();
  });

  it("Stop pressed just as it carries on: the button goes with the line, and a late update doesn't bring the work back", async () => {
    let answer = () => {};
    api.routes["POST /api/v1/orgs/o1/runs/r1/cancel"] = { status: 200, body: {}, wait: new Promise<void>((resolve) => (answer = resolve)) };
    await openChat();
    renderUI(<Chat />);
    update(limited());
    const stop = screen.getByRole("button", { name: "Stop Scout" });
    fireEvent.click(stop);
    expect(stop).toBeDisabled();

    update(turn());
    expect(screen.queryByRole("button", { name: "Stop Scout" })).not.toBeInTheDocument();
    await act(async () => answer());
    emit("run_finished", { data: { status: "cancelled" } });
    update(turn({ detail: "Writing" }));
    expect(state().runs).toEqual([]);
    expect(screen.queryByRole("status", { name: /Working in/ })).not.toBeInTheDocument();
  });

  it("messages written meanwhile say once that they're read when it's done", async () => {
    const mine = { type: "user", id: "u1" };
    await openChat({
      messages: [message("m1", "Find five more", mine), message("m5", "Also in Berlin", mine), message("m6", "And Lahore", mine)],
      runs: [run({ localTurn: limited() }), ...["m5", "m6"].map((id) => run({ id: `r-${id}`, triggerMessageId: id, status: "queued", startedAt: null }))],
    });
    renderUI(<Chat />);
    expect(screen.getByText("@scout reads these when it's done")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send now" })).not.toBeInTheDocument();
    expect(state().bots[0].statusText).toBe("Waiting for your Claude limit"); // not "Thinking…" for the ones behind it
  });

  it("two chats waiting for the same plan are one line on the bot's page", async () => {
    const resumeAt = inMs(2 * HOUR);
    await openChat({ runs: [run({ localTurn: limited({ resumeAt }) })] });
    await openChat({ threadId: "t2", messages: [], runs: [run({ id: "r2", threadId: "t2", localTurn: limited({ id: "lt2", resumeAt }) })] });
    const { container } = renderUI(<BotWaits bot={state().bots[0]} />);
    expect(state().runs).toHaveLength(2);
    expect(within(container).getAllByText(/Your Claude limit resets/)).toHaveLength(1);
  });
});
