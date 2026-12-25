import { describe, expect, it } from "vitest";
import type { Helper, Message, Thread } from "../types";
import { toApproval, toMessage } from "./map";
import { applyRunEvent, continueStoppedRun, retryReply, upsertApproval, withActiveRuns, withUnansweredRuns, withWaitingApprovals, type ChatSlice } from "./run-events";
import type { ApiApproval, ApiLocalTurn, ApiMessage, ApiRun, ApiRunEvent, ApiTask } from "./types";

const thread: Thread = {
  id: "t1", kind: "dm", title: "Scout", botId: "b1", participants: [], lastMessageAt: "2026-11-12T09:00:00Z", lastMessagePreview: "", unread: 0,
};
const start: ChatSlice = { messages: [], threads: [thread], runs: [{ id: "r1", threadId: "t1" }], approvals: [] };

let nextId = 1;
const event = (e: Pick<ApiRunEvent, "kind" | "data"> & { runId?: string | null }) =>
  ({ id: nextId++, threadId: "t1", runId: "r1", createdAt: "2026-11-12T09:00:01Z", ...e }) as ApiRunEvent;
const play = (...events: ApiRunEvent[]) => events.reduce(applyRunEvent, start);
const only = (chat: ChatSlice): Partial<Message> => {
  expect(chat.messages).toHaveLength(1);
  const [m] = chat.messages;
  return { id: m.id, status: m.status, error: m.error, parts: m.parts, author: m.author };
};
const apiMessage = (id: string, text: string, author: ApiMessage["author"], createdAt: string): ApiMessage => ({
  id, threadId: "t1", author, parts: [{ type: "text", text }], status: "complete", createdAt,
});

const started = event({ kind: "run_started", data: { botId: "b1" } });
const delta = (text: string) => event({ kind: "message_delta", data: { messageId: "m1", botId: "b1", text } });
const failed = event({ kind: "run_failed", data: { status: "failed", error: "The model didn't answer." } });
const cancelled = event({ kind: "run_finished", data: { status: "cancelled" } });

describe("a chat's live updates", () => {
  it("thread_updated renames a group and changes who's in it, keeping your unread count", () => {
    const group: Thread = { ...thread, id: "g1", kind: "group", title: "Launch", botId: undefined, leadBotId: "b1", unread: 2, participants: [{ type: "bot", id: "b1" }] };
    const changed = {
      id: "g1", kind: "group" as const, title: "Launch week", botId: null, leadBotId: null, createdBy: "u1",
      participants: [{ type: "user" as const, id: "u1" }, { type: "bot" as const, id: "b2" }],
      lastMessageAt: "2026-11-12T09:00:00Z", lastMessagePreview: "",
    };
    const chat = applyRunEvent({ ...start, threads: [thread, group] }, event({ kind: "thread_updated", runId: null, data: { thread: changed } }));
    const updated = chat.threads.find((t) => t.id === "g1");
    expect(updated).toMatchObject({ title: "Launch week", unread: 2, participants: changed.participants });
    expect(updated?.leadBotId).toBeUndefined();
    expect(chat.threads[0]).toBe(thread);
  });

  it("setting a follow-up shows its card instead of a step, and follow_up_updated says how it is now", () => {
    const step = { toolExecutionId: "x1", tool: "follow-ups.set" };
    const followUp = {
      id: "f1", botId: "b1", threadId: "t1", requesterId: "u1", title: "Check whether Sara replied", instructions: "Look for her reply.",
      dueAt: "2026-11-15T09:00:00Z", status: "waiting" as const, reason: null, until: null, quietTimes: 0, cameBackAt: null, createdAt: "2026-11-12T09:00:00Z",
    };
    const set = play(
      started,
      event({ kind: "tool_started", data: { ...step, risk: "write-internal", args: { title: "Check whether Sara replied" } } }),
      event({ kind: "follow_up_updated", runId: null, data: { followUp } }),
      event({ kind: "tool_finished", data: { ...step, status: "succeeded", result: { id: "f1" }, error: null } }),
      delta("See you Thursday."),
    );
    expect(only(set).parts).toEqual([{ type: "follow-up", followUpId: "f1" }, { type: "text", text: "See you Thursday." }]);
    expect(set.followUps).toMatchObject([{ id: "f1", status: "waiting" }]);

    const cancelled = applyRunEvent(set, event({ kind: "follow_up_updated", runId: null, data: { followUp: { ...followUp, status: "cancelled" } } }));
    expect(cancelled.followUps).toMatchObject([{ id: "f1", status: "cancelled" }]);

    const refused = play(started, event({ kind: "tool_finished", data: { ...step, status: "failed", result: null, error: "At least 5 minutes ahead." } }));
    expect(only(refused).parts).toMatchObject([{ type: "tool-call", status: "failed" }, { type: "text", text: "" }]);
  });

  it("a check that found nothing new leaves no message, and the chat's row is as before", () => {
    const answer = apiMessage("m0", "It's $42 today.", { type: "bot", id: "b1" }, "2026-11-12T08:00:00Z");
    const trigger = apiMessage("m5", "Follow-up: Watch the price", { type: "system", id: null }, "2026-11-12T09:00:00Z");
    const quiet = play(
      event({ kind: "message_saved", runId: null, data: { message: answer } }),
      event({ kind: "message_saved", runId: null, data: { message: trigger } }),
      started,
      event({ kind: "tool_started", data: { toolExecutionId: "x1", tool: "web.read", risk: "read", args: {} } }),
      event({ kind: "run_quiet", data: { messageId: "m5" } }),
      event({ kind: "run_finished", data: { status: "succeeded" } }),
    );
    expect(quiet.messages.map((m) => m.id)).toEqual(["m0"]);
    expect(quiet.runs).toEqual([]);
    expect(quiet.threads[0]).toMatchObject({ lastMessagePreview: "It's $42 today.", lastMessageAt: "2026-11-12T08:00:00Z" });
  });

  it("message_read marks a message the working bot took; its own run stops counting as waiting", () => {
    const mine = toMessage(apiMessage("m9", "Use the new date", { type: "user", id: "u1" }, "2026-11-12T09:00:03Z"));
    const chat: ChatSlice = { ...start, messages: [mine], runs: [{ id: "r1", threadId: "t1" }, { id: "r2", threadId: "t1" }] };
    const read = applyRunEvent(chat, event({ kind: "message_read", data: { messageId: "m9" } }));
    expect(read.messages[0].readWhileWorking).toBe(true);
    const ended = applyRunEvent(read, event({ kind: "run_finished", runId: "r2", data: { status: "cancelled" } }));
    expect(ended.runs.map((r) => r.id)).toEqual(["r1"]);
    expect(applyRunEvent(chat, event({ kind: "message_read", data: { messageId: "gone" } })).messages).toBe(chat.messages);
  });

  it("an answer being checked keeps its words; when the bot fixes it, the new words take their place", () => {
    const check = (state: "checking" | "fixing") => event({ kind: "reply_check", data: { messageId: "m1", botId: "b1", state } });
    const checking = play(started, delta("It's Friday."), check("checking"));
    expect(checking.messages[0]).toMatchObject({ checking: "checking", parts: [{ type: "text", text: "It's Friday." }] });
    const fixing = check("fixing");
    const fixed = [fixing, delta("It's "), delta("Thursday."), fixing].reduce(applyRunEvent, checking); // the last one is a replay
    expect(fixed.messages[0]).toMatchObject({ status: "streaming", parts: [{ type: "text", text: "It's Thursday." }] });
    expect(fixed.messages[0].checking).toBeUndefined();
  });

  it("run_started shows the bot thinking, with no words yet", () => {
    const chat = play(started);
    expect(only(chat)).toMatchObject({ id: "typing-r1", status: "streaming", error: undefined, parts: [{ type: "text", text: "" }] });
    expect(chat.runs).toMatchObject([{ id: "r1", threadId: "t1", botId: "b1" }]);
  });

  it("deltas turn the dots into the reply, chunk by chunk", () => {
    const chat = play(started, delta("Hel"), delta("lo"));
    expect(only(chat)).toMatchObject({ id: "m1", status: "streaming", parts: [{ type: "text", text: "Hello" }] });
    expect(chat.runs[0].messageId).toBe("m1");
  });

  it("message_saved replaces the streamed reply, and the chat list shows it", () => {
    const saved = apiMessage("m1", "Hello there", { type: "bot", id: "b1" }, "2026-11-12T09:00:02Z");
    const chat = play(started, delta("Hel"), event({ kind: "message_saved", data: { message: saved } }));
    expect(only(chat)).toMatchObject({ id: "m1", status: "complete", parts: [{ type: "text", text: "Hello there" }] });
    expect(chat.threads[0]).toMatchObject({ lastMessagePreview: "Hello there", lastMessageAt: "2026-11-12T09:00:02Z" });
  });

  it("a reply stopped before any words leaves nothing behind; one stopped midway keeps its words", () => {
    expect(play(started, cancelled)).toMatchObject({ messages: [{ status: "error", errorCode: "stopped", stoppedRunId: "r1" }], runs: [] });
    const half = play(started, delta("Half"), cancelled).messages[0];
    expect(half).toMatchObject({ status: "error", errorCode: "stopped", error: undefined, parts: [{ type: "text", text: "Half" }] });
    expect(play(cancelled).messages).toEqual([]); // stopped before it started: there's nothing to say
  });

  it("run_failed marks the reply with the reason, even when no words came", () => {
    expect(only(play(started, failed))).toMatchObject({ id: "typing-r1", status: "error", error: "The model didn't answer." });
    expect(only(play(started, delta("Hm"), failed))).toMatchObject({ id: "m1", status: "error", parts: [{ type: "text", text: "Hm" }] });
    expect(play(started, failed).runs).toEqual([]);
  });

  it("a run stopped by its budget says so, so the chat can offer to raise it", () => {
    const error = "Inbox Manager reached its $40 monthly budget. Raise it in the bot's settings.";
    const budget = event({ kind: "run_failed", data: { status: "failed", error, code: "budget" } });
    expect(play(started, budget).messages).toEqual([expect.objectContaining({ status: "error", error, errorCode: "budget" })]);
    expect(play(started, failed).messages[0].errorCode).toBeUndefined();
  });

  it("a run stopped at its limit is continued where it stopped: the same reply streams on", () => {
    const error = "This run reached its limit of 25 model steps.";
    const limit = event({ kind: "run_failed", data: { status: "failed", error, code: "limit" } });
    const stoppedChat = play(started, delta("Checked two of three"), limit);
    const [stopped] = stoppedChat.messages;
    expect(stopped).toMatchObject({ id: "m1", status: "error", errorCode: "limit", stoppedRunId: "r1" });

    const continued = continueStoppedRun(stoppedChat, stopped, "r1");
    expect(continued.messages[0]).toMatchObject({ id: "m1", status: "streaming", error: undefined, stoppedRunId: undefined });
    expect(continued.runs).toEqual([expect.objectContaining({ id: "r1", messageId: "m1" })]);
    const resumed = event({ kind: "run_resumed", data: { botId: "b1", after: "limit" } });
    const more = event({ kind: "message_delta", data: { messageId: "m1", botId: "b1", text: "\n\nand the third." } });
    const after = [resumed, more].reduce(applyRunEvent, continued);
    expect(after.messages[0]).toMatchObject({ status: "streaming", parts: [{ type: "text", text: "Checked two of three\n\nand the third." }] });
  });

  it("a reply that answered at its limit goes on in the same message, and the finished one drops the notice", () => {
    const saved = (text: string, stopped: boolean) =>
      event({
        kind: "message_saved",
        data: {
          message: {
            id: "m1", threadId: "t1", author: { type: "bot", id: "b1" }, status: "complete", createdAt: "2026-11-27T10:00:00Z",
            parts: [{ type: "text", text }, ...(stopped ? [{ type: "limit-stop", runId: "r1", text: "This run reached its limit of 50 model steps." }] : [])],
          },
        },
      });
    const finished = event({ kind: "run_finished", data: { status: "succeeded", code: "limit" } });
    const chat = play(started, delta("Two of three."), saved("Two of three.", true), finished);
    expect(chat.messages[0]).toMatchObject({ id: "m1", status: "complete", errorCode: "limit", stoppedRunId: "r1" });

    const continued = continueStoppedRun(chat, chat.messages[0], "r1");
    expect(continued.messages[0]).toMatchObject({ status: "streaming", errorCode: undefined });
    const resumed = event({ kind: "run_resumed", data: { botId: "b1", after: "limit" } });
    const more = event({ kind: "message_delta", data: { messageId: "m1", botId: "b1", text: "\n\nAnd the third." } });
    const going = [resumed, more].reduce(applyRunEvent, continued);
    expect(going.messages).toEqual([expect.objectContaining({ status: "streaming", parts: [{ type: "text", text: "Two of three.\n\nAnd the third." }] })]);

    const whole = applyRunEvent(going, saved("Two of three.\n\nAnd the third.", false));
    expect(whole.messages).toHaveLength(1);
    expect(whole.messages[0]).toMatchObject({ status: "complete" });
    expect(whole.messages[0].errorCode).toBeUndefined();
  });

  it("a bot's plan shows as a checklist above its words, and the newest plan replaces it", () => {
    const plan = (done: boolean) =>
      event({
        kind: "plan_updated",
        data: {
          messageId: "m1", botId: "b1",
          part: { type: "work-log", title: "Plan", items: [{ label: "Check the team", done, active: !done }] },
        },
      });
    const chat = play(started, delta("Checking"), plan(false), plan(true));
    expect(chat.messages[0].parts).toEqual([
      { type: "work-log", title: "Plan", items: [{ label: "Check the team", done: true, active: false }] },
      { type: "text", text: "Checking" },
    ]);
    // Before any words: the plan holds the stand-in reply.
    expect(play(started, plan(false)).messages[0]).toMatchObject({ id: "typing-r1", parts: [{ type: "work-log" }, { type: "text", text: "" }] });
  });

  it("helpers show in one line of the reply, each as it is now, and Stop ends the ones still at work", () => {
    const helper = (n: number, status: Helper["status"] = "working", pages: Helper["pages"] = []): Helper => ({ n, lookingFor: `Tool ${n}`, status, pages });
    const page = { title: "Pricing", url: "https://tool0.example/pricing" };
    const update = (...helpers: Helper[]) => event({ kind: "helpers_updated", data: { messageId: "m1", botId: "b1", id: "h1", helpers } });
    const sent = update(helper(0), helper(1));
    const chat = play(started, sent, update(helper(0, "done", [page])));
    expect(chat.messages[0].parts).toEqual([
      { type: "helpers", id: "h1", helpers: [helper(0, "done", [page]), helper(1)] },
      { type: "text", text: "" },
    ]);
    // Seen again when the chat is opened in the middle: nothing doubles.
    expect(play(started, sent, sent).messages[0].parts).toHaveLength(2);

    const stopped = applyRunEvent(chat, event({ kind: "run_finished", data: { status: "cancelled" } }));
    expect(stopped.messages[0].parts[0]).toMatchObject({ helpers: [{ status: "done" }, { status: "failed", error: "Stopped before it finished." }] });
  });

  it("your own saved message (no run) is added once, however often it arrives", () => {
    const mine = apiMessage("m5", "Hi", { type: "user", id: "u1" }, "2026-11-12T09:00:03Z");
    const saved = event({ kind: "message_saved", runId: null, data: { message: mine } });
    expect(play(saved, saved).messages.map((m) => m.id)).toEqual(["m5"]);
  });

  it("your message is never there twice: the saved one takes the place of the one being sent", () => {
    const mine = apiMessage("m5", "Hi", { type: "user", id: "u1" }, "2026-11-12T09:00:03Z");
    const sending: Message = { ...toMessage(mine), id: "local-1", status: undefined };
    const saved = event({ kind: "message_saved", runId: null, data: { message: mine } });
    const ids = (messages: Message[]) => applyRunEvent({ ...start, messages }, saved).messages.map((m) => m.id);
    expect(ids([sending])).toEqual(["m5"]);
    // Sent twice: only one of them is saved so far. One that failed, or says something else, stays.
    expect(ids([sending, { ...sending, id: "local-2" }])).toEqual(["m5", "local-2"]);
    expect(ids([{ ...sending, status: "error" }])).toEqual(["local-1", "m5"]);
    expect(ids([{ ...sending, parts: [{ type: "text", text: "Hello" }] }])).toEqual(["local-1", "m5"]);
  });
});

/* ---------- Tools and approvals ---------- */

const apiApproval = (patch: Partial<ApiApproval> = {}): ApiApproval => ({
  id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "demo.send_email",
  title: "Send an email", summary: "Send an email to sara@acme.dev: Launch", riskClass: "external-send",
  reason: "level=Ask before acting · risk=external-send · tainted=no → ask", tainted: false,
  args: { to: "sara@acme.dev", subject: "Launch", body: "" }, finalArgs: null, argsSchema: null,
  preview: [{ label: "To", value: "sara@acme.dev" }], status: "pending",
  requestedAt: "2026-11-12T09:00:01", expiresAt: "2026-11-15T09:00:01", decidedAt: null, decidedBy: null,
  ...patch,
});

const toolStarted = (id = "x0", tool = "demo.read_inbox") =>
  event({ kind: "tool_started", data: { toolExecutionId: id, tool, risk: "read", args: {} } });
const toolFinished = (status: "succeeded" | "failed" | "denied" | "unknown", id = "x0", error: string | null = null) =>
  event({ kind: "tool_finished", data: { toolExecutionId: id, tool: "demo.read_inbox", status, result: null, error } });
const requested = (patch: Partial<ApiApproval> = {}) => event({ kind: "approval_requested", data: { approval: apiApproval(patch) } });
const decided = (patch: Partial<ApiApproval>) => event({ kind: "approval_decided", data: { approval: apiApproval(patch) } });
const resumed = event({ kind: "run_resumed", data: { botId: "b1" } });
const needsAttention = event({ kind: "run_needs_attention", data: { status: "needs_attention", error: "Check the outbox." } });

describe("tools and approvals in a chat", () => {
  it("a tool call shows as a line above the reply's text, then its outcome", () => {
    const running = play(started, delta("Let me look. "), toolStarted());
    expect(only(running).parts).toEqual([
      { type: "tool-call", toolExecutionId: "x0", tool: "demo.read_inbox", status: "running" },
      { type: "text", text: "Let me look. " },
    ]);
    const done = applyRunEvent(running, toolFinished("succeeded"));
    expect(only(done).parts?.[0]).toEqual({ type: "tool-call", toolExecutionId: "x0", tool: "demo.read_inbox", status: "succeeded" });
  });

  it("a cloud computer's command keeps what it ran and what came back, even once the reply is saved", () => {
    const args = { command: "pnpm test", cwd: "/root/app" };
    const result = { exitCode: 1, output: "FAIL", seconds: 2, cwd: "/root/app" };
    const runCommand = event({ kind: "tool_started", data: { toolExecutionId: "x1", tool: "computer.run", risk: "write-external", args } });
    const ranCommand = event({ kind: "tool_finished", data: { toolExecutionId: "x1", tool: "computer.run", status: "succeeded", result, error: null } });
    const chat = play(started, toolStarted(), runCommand, ranCommand);
    expect(only(chat).parts?.find((p) => p.type === "tool-call" && p.toolExecutionId === "x1")).toEqual({
      type: "tool-call", toolExecutionId: "x1", tool: "computer.run", status: "succeeded", args, result,
    });
    // Other tools keep only their outcome, so chats stay small.
    expect(only(chat).parts?.find((p) => p.type === "tool-call" && p.toolExecutionId === "x0")).not.toHaveProperty("args");

    // An API that saves the line without them: the ones shown live stay.
    const saved = applyRunEvent(chat, event({
      kind: "message_saved",
      data: { message: { id: "m1", threadId: "t1", author: { type: "bot", id: "b1" }, status: "complete", createdAt: "2026-11-12T09:00:05", parts: [
        { type: "tool-call", toolExecutionId: "x1", tool: "computer.run", status: "succeeded" }, { type: "text", text: "Tests fail." },
      ] } },
    }));
    expect(saved.messages.find((m) => m.id === "m1")?.parts[0]).toEqual({ type: "tool-call", toolExecutionId: "x1", tool: "computer.run", status: "succeeded", args, result });
  });

  it("a refused call (no tool_started) still gets its line, with why", () => {
    const chat = play(started, toolFinished("denied", "x9", "Not allowed at this level."));
    expect(only(chat).parts?.[0]).toMatchObject({ type: "tool-call", toolExecutionId: "x9", status: "denied", error: "Not allowed at this level." });
  });

  it("approval_requested puts the card in the reply, stores the approval and pauses the run", () => {
    const chat = play(started, delta("Sending now."), requested());
    expect(only(chat)).toMatchObject({ id: "m1", status: "complete", parts: [{ type: "approval", approvalId: "a1" }, { type: "text", text: "Sending now." }] });
    expect(chat.approvals).toEqual([toApproval(apiApproval())]);
    expect(chat.approvals[0].requestedAt).toBe("2026-11-12T09:00:01Z");
    expect(chat.runs).toMatchObject([{ id: "r1", threadId: "t1", botId: "b1", messageId: "m1", status: "waiting_approval" }]);
  });

  it("before any words, the card sits in the thinking reply, which stops showing dots", () => {
    const chat = play(started, requested());
    expect(only(chat)).toMatchObject({ id: "typing-r1", status: "complete", parts: [{ type: "approval", approvalId: "a1" }, { type: "text", text: "" }] });
  });

  it("approval_decided updates the card live; run_resumed has the bot thinking again", () => {
    const decidedBy = { id: "u1", name: "Ali" };
    const chat = play(started, requested(), decided({ status: "approved", decidedBy, decidedAt: "2026-11-12T09:01:00Z" }), resumed);
    expect(chat.approvals[0]).toMatchObject({ status: "approved", decidedBy: "u1", decidedByName: "Ali", decidedAt: "2026-11-12T09:01:00Z" });
    expect(chat.runs[0].status).toBe("running");
    expect(only(chat).status).toBe("streaming");
  });

  it("the resumed run's words take over the reply, and the saved reply keeps the card and tool lines", () => {
    const savedReply = {
      ...apiMessage("m1", "Sent.", { type: "bot", id: "b1" }, "2026-11-12T09:02:00Z"),
      parts: [{ type: "approval", approvalId: "a1" }, { type: "text", text: "Sent." }],
    };
    const chat = play(
      started, requested(), decided({ status: "approved" }), resumed,
      toolStarted("x1", "demo.send_email"), toolFinished("succeeded", "x1"), delta("Sent."),
      event({ kind: "message_saved", data: { message: savedReply } }),
    );
    expect(only(chat)).toMatchObject({
      id: "m1", status: "complete",
      parts: [{ type: "approval", approvalId: "a1" }, { type: "tool-call", toolExecutionId: "x1", status: "succeeded" }, { type: "text", text: "Sent." }],
    });
  });

  it("a reply saved with its tool lines is used as saved, in the order the calls were made", () => {
    const savedParts = [
      { type: "tool-call", toolExecutionId: "x0", tool: "demo.read_inbox", status: "succeeded" },
      { type: "approval", approvalId: "a1" },
      { type: "tool-call", toolExecutionId: "x1", tool: "demo.send_email", status: "succeeded" },
      { type: "text", text: "Sent." },
    ];
    const savedReply = { ...apiMessage("m1", "Sent.", { type: "bot", id: "b1" }, "2026-11-12T09:02:00Z"), parts: savedParts };
    const chat = play(
      started, toolStarted("x0", "demo.read_inbox"), toolFinished("succeeded", "x0"), requested(), decided({ status: "approved" }), resumed,
      toolStarted("x1", "demo.send_email"), toolFinished("succeeded", "x1"), delta("Sent."),
      event({ kind: "message_saved", data: { message: savedReply } }),
    );
    expect(only(chat).parts).toEqual(savedParts);
  });

  it("stopping a waiting run keeps the card, which shows it expired", () => {
    const chat = play(started, requested(), decided({ status: "expired" }), cancelled);
    expect(only(chat).parts?.[0]).toEqual({ type: "approval", approvalId: "a1" });
    expect(chat.approvals[0].status).toBe("expired");
    expect(chat.runs).toEqual([]);
  });

  it("run_needs_attention pauses the run with the reason", () => {
    const chat = play(started, delta("Sending"), needsAttention);
    expect(chat.runs[0]).toMatchObject({ status: "needs_attention", error: "Check the outbox." });
    expect(only(chat).status).toBe("complete");
  });

  it("a send that may have gone out stops spinning and says so, and the run waits for a person", () => {
    const why = "gmail.send may have been done: it took longer than 30 seconds.";
    const chat = play(started, toolStarted(), toolFinished("unknown", "x0", why), needsAttention);
    expect(only(chat).parts?.[0]).toEqual({ type: "tool-call", toolExecutionId: "x0", tool: "demo.read_inbox", status: "unknown", error: why });
    expect(chat.runs[0]).toMatchObject({ status: "needs_attention" });
  });

  it("an approval for a run we never saw start still shows, in a stand-in reply", () => {
    const chat = applyRunEvent({ ...start, runs: [] }, requested());
    expect(only(chat)).toMatchObject({ id: "typing-r1", author: { type: "bot", id: "b1" } });
    expect(chat.runs).toMatchObject([{ id: "r1", threadId: "t1", botId: "b1", status: "waiting_approval" }]);
  });
});

describe("withWaitingApprovals (a chat that just loaded)", () => {
  it("shows a waiting approval in a stand-in reply and marks its run as waiting", () => {
    const chat = withWaitingApprovals({ ...start, runs: [] }, [toApproval(apiApproval())]);
    expect(only(chat)).toMatchObject({ id: "typing-r1", status: "complete", parts: [{ type: "approval", approvalId: "a1" }, { type: "text", text: "" }] });
    expect(chat.runs).toEqual([{ id: "r1", threadId: "t1", botId: "b1", status: "waiting_approval" }]);
  });

  it("leaves decided approvals, and ones already in a message, to their messages", () => {
    const saved = toMessage({ ...apiMessage("m1", "Sent.", { type: "bot", id: "b1" }, "2026-11-12T09:02:00Z"), parts: [{ type: "approval", approvalId: "a1" }] });
    const approvals = [toApproval(apiApproval()), toApproval(apiApproval({ id: "a2", status: "denied" }))];
    const chat = withWaitingApprovals({ ...start, runs: [], messages: [saved] }, approvals);
    expect(chat.messages).toEqual([saved]);
    expect(chat.runs).toEqual([]);
    expect(chat.approvals.map((a) => a.id).sort()).toEqual(["a1", "a2"]);
  });
});

describe("decisions are final", () => {
  it("an older pending copy (a slow list, a replayed event) never undoes a decision", () => {
    const decidedChat = play(requested(), decided({ status: "approved" }));
    const replayed = applyRunEvent(decidedChat, requested());
    expect(replayed.approvals[0].status).toBe("approved");
    expect(upsertApproval(replayed.approvals, toApproval(apiApproval()))[0].status).toBe("approved");
    // …while a newer decision still replaces an older one.
    expect(upsertApproval(replayed.approvals, toApproval(apiApproval({ status: "expired" })))[0].status).toBe("expired");
  });

  it("a request replayed after the run finished doesn't bring the run back as waiting", () => {
    const chat = play(started, requested(), decided({ status: "expired" }), cancelled, requested());
    expect(chat.runs).toEqual([]);
    expect(chat.endedRunIds).toEqual(["r1"]);
    const late = play(started, cancelled, requested({ id: "a2" }));
    expect(late.runs).toEqual([]);
    expect(late.messages).toMatchObject([{ status: "error", errorCode: "stopped" }]); // no stand-in reply typing forever
  });

  it("a chat that loads an approval already decided here doesn't pause its run again", () => {
    const decidedHere = play(requested(), decided({ status: "approved" }), resumed);
    const chat = withWaitingApprovals(decidedHere, [toApproval(apiApproval())]);
    expect(chat.approvals[0].status).toBe("approved");
    expect(chat.runs[0].status).toBe("running");
  });
});

/* ---------- A chat opened later ---------- */

const apiRun = (patch: Partial<ApiRun> = {}): ApiRun => ({
  id: "r1", botId: "b1", threadId: "t1", triggerMessageId: "m0", replyMessageId: null, status: "running",
  stepsUsed: 1, maxSteps: 10, maxSeconds: 300, error: null,
  createdAt: "2026-11-12T09:00:00", startedAt: "2026-11-12T09:00:01", finishedAt: null,
  ...patch,
});
const empty: ChatSlice = { ...start, runs: [] };

describe("a long task that goes on by itself (ADR 0054)", () => {
  it("run_round says which round it is in, and its end takes that away", () => {
    const later = play(started, delta("Two done. "), event({ kind: "run_round", data: { round: 2, of: 4 } }));
    expect(later.runs[0].round).toEqual({ number: 2, of: 4 });
    expect(only(later)).toMatchObject({ status: "streaming" });
    expect(applyRunEvent(later, cancelled).runs).toEqual([]);
  });

  it("a chat opened in the middle of it knows the round too; the first round is nothing to mention", () => {
    expect(withActiveRuns(empty, "t1", [apiRun({ round: 3, rounds: 4 })]).runs[0].round).toEqual({ number: 3, of: 4 });
    expect(withActiveRuns(empty, "t1", [apiRun({ round: 1, rounds: 4 })]).runs[0].round).toBeUndefined();
  });
});

describe("withActiveRuns (the chat's runs that haven't finished, when it opens)", () => {
  it("a running bot shows thinking", () => {
    const chat = withActiveRuns(empty, "t1", [apiRun()]);
    expect(only(chat)).toMatchObject({ id: "typing-r1", status: "streaming", author: { type: "bot", id: "b1" } });
    expect(chat.messages[0].createdAt).toBe("2026-11-12T09:00:01Z");
    expect(chat.runs).toEqual([{ id: "r1", threadId: "t1", botId: "b1", status: undefined, error: undefined, triggerMessageId: "m0" }]);
  });

  it("a queued run can be stopped but isn't typing yet", () => {
    const chat = withActiveRuns(empty, "t1", [apiRun({ status: "queued", startedAt: null })]);
    expect(chat.messages).toEqual([]);
    expect(chat.runs).toHaveLength(1);
  });

  it("a paused run waits for a decision; a stuck one needs attention, with why", () => {
    expect(withActiveRuns(empty, "t1", [apiRun({ status: "waiting_approval" })]).runs[0]).toMatchObject({ status: "waiting_approval" });
    const stuck = withActiveRuns(empty, "t1", [apiRun({ status: "needs_attention", error: "Check the outbox." })]);
    expect(stuck.runs).toEqual([{ id: "r1", threadId: "t1", botId: "b1", status: "needs_attention", error: "Check the outbox." }]);
    expect(stuck.messages).toEqual([]);
  });

  it("is the truth for this chat's runs: ones not listed have ended, except one you just started", () => {
    const before: ChatSlice = {
      ...empty,
      runs: [
        { id: "old", threadId: "t1", botId: "b1", status: "waiting_approval" },
        { id: "sent", threadId: "t1" },
        { id: "other", threadId: "t9", botId: "b2" },
      ],
    };
    expect(withActiveRuns(before, "t1", []).runs.map((r) => r.id)).toEqual(["sent", "other"]);
  });

  it("the stream then carries on from there: the next words take over the thinking reply", () => {
    const chat = [delta("Hello")].reduce(applyRunEvent, withActiveRuns(empty, "t1", [apiRun()]));
    expect(only(chat)).toMatchObject({ id: "m1", status: "streaming", parts: [{ type: "text", text: "Hello" }] });
  });

  it("an approved card whose run is still going shows in its stand-in reply", () => {
    const runs = [apiRun()];
    const withCards = withWaitingApprovals(empty, [toApproval(apiApproval({ status: "approved" }))], runs);
    const chat = withActiveRuns(withCards, "t1", runs);
    expect(only(chat)).toMatchObject({ id: "typing-r1", parts: [{ type: "approval", approvalId: "a1" }, { type: "text", text: "" }] });
    expect(chat.runs[0].status).toBeUndefined();
  });

  it("a pending approval whose run isn't going any more gets no stand-in", () => {
    const chat = withWaitingApprovals(empty, [toApproval(apiApproval())], []);
    expect(chat.messages).toEqual([]);
    expect(chat.runs).toEqual([]);
  });
});

describe("a chat that opens mid-reply (the list, then the stream replays from replayFrom)", () => {
  const at = (id: number, e: ApiRunEvent): ApiRunEvent => ({ ...e, id });
  const startedAt = (id: number, runId = "r1") => at(id, event({ kind: "run_started", runId, data: { botId: "b1" } }));
  const deltaAt = (id: number, text: string, runId = "r1", messageId = "m1") =>
    at(id, event({ kind: "message_delta", runId, data: { messageId, botId: "b1", text } }));
  const finishedAt = (id: number, runId = "r1") => at(id, event({ kind: "run_finished", runId, data: { status: "succeeded" } }));
  const savedAt = (id: number, runId: string, message: ApiMessage) => at(id, event({ kind: "message_saved", runId, data: { message } }));

  it("a run that started after the list was read keeps going (Stop shows, the bot is busy)", () => {
    const streamed = [startedAt(11, "r2")].reduce(applyRunEvent, empty);
    const chat = withActiveRuns(streamed, "t1", [], 10);
    expect(chat.runs).toMatchObject([{ id: "r2", botId: "b1", lastEventId: 11 }]);
    expect(chat.messages.map((m) => m.id)).toEqual(["typing-r2"]);
  });

  it("a run heard only before the list, and not in it, has ended: its dots go and it can't come back", () => {
    const streamed = [startedAt(9, "r2")].reduce(applyRunEvent, empty);
    const chat = withActiveRuns(streamed, "t1", [], 10);
    expect(chat.runs).toEqual([]);
    expect(chat.messages).toEqual([]);
    expect(applyRunEvent(chat, startedAt(9, "r2")).runs).toEqual([]);
  });

  it("replaying the run from its start rebuilds the whole reply, whichever arrives first", () => {
    const replay = [startedAt(5), deltaAt(6, "Hello"), deltaAt(8, " there")];
    const listFirst = replay.reduce(applyRunEvent, withActiveRuns(empty, "t1", [apiRun()], 8));
    const streamFirst = withActiveRuns(replay.reduce(applyRunEvent, empty), "t1", [apiRun()], 8);
    for (const chat of [listFirst, streamFirst]) {
      expect(only(chat)).toMatchObject({ id: "m1", status: "streaming", parts: [{ type: "text", text: "Hello there" }] });
      expect(chat.runs).toMatchObject([{ id: "r1", messageId: "m1", lastEventId: 8 }]);
    }
  });

  it("words seen before (the chat opened again, or a reconnect) aren't added twice", () => {
    const once = [startedAt(5), deltaAt(6, "Hello")].reduce(applyRunEvent, empty);
    const again = [startedAt(5), deltaAt(6, "Hello"), deltaAt(7, "!")].reduce(applyRunEvent, once);
    expect(only(again).parts).toEqual([{ type: "text", text: "Hello!" }]);
  });

  it("another run's words replayed into its saved reply leave the saved text whole", () => {
    const savedReply = apiMessage("m2", "Done.", { type: "bot", id: "b1" }, "2026-11-12T09:00:02Z");
    const page: ChatSlice = { ...empty, messages: [toMessage(savedReply)] };
    const replay = [startedAt(3, "r2"), deltaAt(4, "Done.", "r2", "m2"), savedAt(5, "r2", savedReply), finishedAt(6, "r2")];
    let chat = page;
    for (const e of replay) {
      chat = applyRunEvent(chat, e);
      expect(chat.messages.find((m) => m.id === "m2")?.parts).toEqual([{ type: "text", text: "Done." }]);
    }
    expect(only(chat).parts).toEqual([{ type: "text", text: "Done." }]);
    expect(chat.runs).toEqual([]);
    // Its words, replayed when the run isn't known here at all, are skipped too.
    expect(only(applyRunEvent(page, deltaAt(4, "Done.", "r2", "m2"))).parts).toEqual([{ type: "text", text: "Done." }]);
  });
});

/* ---------- Handoffs (ADR 0014) ---------- */

describe("handoffs: cards that move on, a parent that waits, then a new answer", () => {
  const apiTask = (id: string, patch: Partial<ApiTask> = {}): ApiTask => ({
    id, threadId: "t1", parentRunId: "r1", childRunId: `c-${id}`, messageId: "m1", fromBotId: "b1", toBotId: "b2",
    task: "Draft openers", status: "queued", resultMessageId: null, resultPreview: null, error: null, errorCode: null,
    createdAt: "2026-11-12T09:00:01Z", startedAt: null, finishedAt: null, deadlineAt: "2026-11-12T10:00:01Z", ...patch,
  });
  const card = (taskId: string, patch: Record<string, unknown> = {}) => ({
    type: "handoff", taskId, fromBotId: "b1", toBotId: "b2", task: "Draft openers", status: "queued",
    resultMessageId: null, resultPreview: null, error: null, errorCode: null, ...patch,
  });
  const handoffMessage = (...cards: Record<string, unknown>[]): ApiMessage => ({
    id: "m1", threadId: "t1", author: { type: "bot", id: "b1" }, status: "complete", createdAt: "2026-11-12T09:00:01Z",
    parts: [{ type: "text", text: "I'll ask Sales." }, ...cards],
  });
  const saved = (message: ApiMessage) => event({ kind: "message_saved", data: { message } });
  const updated = (task: ApiTask) => event({ kind: "task_updated", data: { task } });
  const waiting = (...taskIds: string[]) => event({ kind: "run_waiting_handoff", data: { status: "waiting_handoff", taskIds } });
  const resumedAfterTasks = () => event({ kind: "run_resumed", data: { botId: "b1", after: "tasks" } });
  const cardsOf = (chat: ChatSlice) => chat.messages.find((m) => m.id === "m1")!.parts.filter((p) => p.type === "handoff");

  it("a saved handoff card arrives with its nulls left out", () => {
    const chat = play(started, saved(handoffMessage(card("k1"))));
    expect(cardsOf(chat)).toEqual([{ type: "handoff", taskId: "k1", fromBotId: "b1", toBotId: "b2", task: "Draft openers", status: "queued" }]);
  });

  it("task_updated moves the card on: working, then done with a preview and the reply's id", () => {
    const chat = play(
      started, saved(handoffMessage(card("k1"))), updated(apiTask("k1", { status: "working" })),
      updated(apiTask("k1", { status: "done", resultMessageId: "m7", resultPreview: "Three drafts are ready." })),
    );
    expect(cardsOf(chat)).toEqual([expect.objectContaining({ status: "done", resultMessageId: "m7", resultPreview: "Three drafts are ready." })]);
  });

  it("a failed task carries its error and code; a cancelled one its reason", () => {
    const failed = play(saved(handoffMessage(card("k1"), card("k2"))),
      updated(apiTask("k1", { status: "failed", error: "Sales reached its budget.", errorCode: "budget" })),
      updated(apiTask("k2", { status: "cancelled", error: "Cancelled: Chief stopped before it finished." })),
    );
    expect(cardsOf(failed)).toEqual([
      expect.objectContaining({ taskId: "k1", status: "failed", error: "Sales reached its budget.", errorCode: "budget" }),
      expect.objectContaining({ taskId: "k2", status: "cancelled", error: "Cancelled: Chief stopped before it finished." }),
    ]);
  });

  it("only the card with that task id changes", () => {
    const chat = play(saved(handoffMessage(card("k1"), card("k2"))), updated(apiTask("k2", { status: "working" })));
    expect(cardsOf(chat).map((p) => p.status)).toEqual(["queued", "working"]);
  });

  it("never moves a card backwards: an older update (a replay) is ignored", () => {
    const done = apiTask("k1", { status: "done", resultPreview: "Ready." });
    const chat = play(saved(handoffMessage(card("k1"))), updated(done), updated(apiTask("k1", { status: "working" })), updated(apiTask("k1")));
    expect(cardsOf(chat)).toEqual([expect.objectContaining({ status: "done", resultPreview: "Ready." })]);
  });

  it("the same update twice changes nothing more", () => {
    const working = apiTask("k1", { status: "working" });
    const once = play(saved(handoffMessage(card("k1"))), updated(working));
    const twice = applyRunEvent(once, { ...updated(working) });
    expect(cardsOf(twice)).toEqual(cardsOf(once));
  });

  it("an update that arrives before its card is kept, and the card shows it when it comes", () => {
    const chat = play(updated(apiTask("k1", { status: "working" })), saved(handoffMessage(card("k1"))));
    expect(cardsOf(chat)).toEqual([expect.objectContaining({ status: "working" })]);
  });

  it("an older save of the handoff message (a replay) doesn't undo a card's progress", () => {
    const chat = play(saved(handoffMessage(card("k1", { status: "done", resultPreview: "Ready." }))), saved(handoffMessage(card("k1"))));
    expect(cardsOf(chat)).toEqual([expect.objectContaining({ status: "done", resultPreview: "Ready." })]);
  });

  it("run_waiting_handoff pauses the run with the tasks it waits for; its message stops streaming", () => {
    const chat = play(started, delta("I'll ask Sales."), waiting("k1", "k2"));
    expect(chat.runs).toMatchObject([{ id: "r1", status: "waiting_handoff", taskIds: ["k1", "k2"] }]);
    expect(only(chat).status).toBe("complete");
  });

  it("a run that has finished isn't brought back by a late waiting event", () => {
    expect(play(started, cancelled, waiting("k1")).runs).toEqual([]);
  });

  it("run_resumed after tasks starts a new message: the handoff message stays complete", () => {
    const chat = play(started, delta("I'll ask Sales."), waiting("k1"), resumedAfterTasks());
    expect(chat.messages.map((m) => [m.id, m.status])).toEqual([["m1", "complete"], ["typing-r1", "streaming"]]);
    expect(chat.runs).toMatchObject([{ id: "r1", status: "running", messageId: undefined, taskIds: undefined }]);

    const answer = [
      event({ kind: "message_delta", data: { messageId: "m9", botId: "b1", text: "Here's the plan." } }),
    ].reduce(applyRunEvent, chat);
    expect(answer.messages.map((m) => [m.id, m.status])).toEqual([["m1", "complete"], ["m9", "streaming"]]);
    expect(answer.messages[0].parts).toEqual([{ type: "text", text: "I'll ask Sales." }]);
  });

  it("run_resumed with no `after` (an older event) is an approval: the same message goes on", () => {
    const resumed = event({ kind: "run_resumed", data: { botId: "b1" } });
    const chat = play(started, delta("Half"), waiting("k1"), resumed);
    expect(only(chat)).toMatchObject({ id: "m1", status: "streaming" });
  });

  it("a replayed run_resumed after tasks doesn't bring the dots back once the answer has words", () => {
    const resumedAt = { ...resumedAfterTasks(), id: 10_000 };
    const words = { ...event({ kind: "message_delta", data: { messageId: "m9", botId: "b1", text: "Plan." } }), id: 10_001 };
    const chat = [resumedAt, words, resumedAt].reduce(applyRunEvent, play(started, waiting("k1")));
    expect(chat.messages.map((m) => m.id)).toEqual(["m9"]);
  });

  it("a run_waiting_handoff replayed after run_resumed doesn't pause the run again", () => {
    const pausedAt = { ...waiting("k1"), id: 20_000 };
    const resumedAt = { ...resumedAfterTasks(), id: 20_001 };
    const chat = [pausedAt, resumedAt, pausedAt].reduce(applyRunEvent, play(started, delta("I'll ask Sales.")));
    expect(chat.runs).toMatchObject([{ id: "r1", status: "running", taskIds: undefined }]);
    expect(chat.messages.map((m) => [m.id, m.status])).toEqual([["m1", "complete"], ["typing-r1", "streaming"]]);
  });

  it("a chat reloaded mid-wait: an update before the saves still ends with the card done and the new answer", () => {
    const loaded = { ...empty, messages: [toMessage(handoffMessage(card("k1", { status: "working" })))] };
    const opened = withActiveRuns(loaded, "t1", [apiRun({ status: "waiting_handoff", replyMessageId: null })]);
    const reply = apiMessage("m7", "Three drafts are ready.", { type: "bot", id: "b2" }, "2026-11-12T09:00:05Z");
    const answer = apiMessage("m9", "Here's the plan.", { type: "bot", id: "b1" }, "2026-11-12T09:00:07Z");
    const chat = [
      updated(apiTask("k1", { status: "done", resultMessageId: "m7", resultPreview: "Three drafts are ready." })),
      event({ kind: "message_saved", runId: "c-k1", data: { message: reply } }),
      saved(handoffMessage(card("k1", { status: "working" }))), // the parent's older save, arriving late
      resumedAfterTasks(),
      event({ kind: "message_saved", data: { message: answer } }),
    ].reduce(applyRunEvent, opened);
    expect(cardsOf(chat)).toEqual([expect.objectContaining({ status: "done", resultMessageId: "m7" })]);
    expect(chat.messages.map((m) => [m.id, m.status])).toEqual([["m1", "complete"], ["m7", "complete"], ["m9", "complete"]]);
    expect(chat.runs).toMatchObject([{ id: "r1", status: "running" }]);
  });

  it("withActiveRuns: a waiting_handoff run is paused, with no thinking dots", () => {
    const chat = withActiveRuns(empty, "t1", [apiRun({ status: "waiting_handoff" })]);
    expect(chat.runs).toEqual([{ id: "r1", threadId: "t1", botId: "b1", status: "waiting_handoff", error: undefined }]);
    expect(chat.messages).toEqual([]);
  });
});

describe("a turn on a member's desktop (ADR 0033)", () => {
  const turn = (patch: Partial<ApiLocalTurn> = {}): ApiLocalTurn => ({
    id: "lt1", state: "queued", desktopId: "d1", desktopName: "Ali's PC", agent: "claude-code", agentName: "Claude Code", model: "sonnet", detail: null, ...patch,
  });
  const turnUpdated = (patch: Partial<ApiLocalTurn> = {}, createdAt = "2026-11-12T09:00:05Z") =>
    ({ ...event({ kind: "local_turn_updated", data: { runId: "r1", botId: "b1", turn: turn(patch) } }), createdAt }) as ApiRunEvent;

  it("the run waits for the desktop while the bot is shown working, then its words stream in from the desktop", () => {
    const waiting = play(started, turnUpdated());
    expect(waiting.runs).toMatchObject([{ id: "r1", botId: "b1", status: "waiting_desktop", localTurn: { state: "queued", desktopName: "Ali's PC" } }]);
    expect(only(waiting)).toMatchObject({ id: "typing-r1", status: "streaming" });

    const working = [turnUpdated({ state: "working" }, "2026-11-12T09:00:07Z"), turnUpdated({ state: "working", detail: "Reading files…" }), delta("Found it.")]
      .reduce(applyRunEvent, waiting);
    expect(working.runs[0]).toMatchObject({ status: "waiting_desktop", localTurn: { state: "working", detail: "Reading files…", startedAt: "2026-11-12T09:00:07Z" } });
    expect(only(working)).toMatchObject({ id: "m1", status: "streaming", parts: [{ type: "text", text: "Found it." }] });
  });

  it("a chat that opens on a turn already made shows the bot working with it", () => {
    const chat = play(turnUpdated({ state: "working" }));
    expect(chat.runs[0]).toMatchObject({ status: "waiting_desktop", botId: "b1" });
    expect(only(chat)).toMatchObject({ id: "typing-r1", status: "streaming" });
  });

  it("when the turn ends the run carries on by itself, and a replayed older update doesn't bring the wait back", () => {
    const queued = turnUpdated();
    const ended = play(started, queued, turnUpdated({ state: "succeeded" }));
    expect(ended.runs[0].status).toBe("running");
    expect(ended.runs[0].localTurn).toBeUndefined();
    expect(applyRunEvent(ended, queued).runs[0].status).toBe("running");
  });

  it("an update for a run that has finished changes nothing", () => {
    const done = play(started, cancelled);
    expect(applyRunEvent(done, turnUpdated({ state: "working" }))).toEqual(done);
  });

  it("a local agent's question shows its card but doesn't pause the run: the desktop waits for the answer, not the run", () => {
    const desktop = { id: "d1", name: "Ali's PC", agent: "claude-code", agentName: "Claude Code" };
    const chat = play(started, turnUpdated({ state: "working" }), requested({ desktop }));
    expect(chat.runs[0].status).toBe("waiting_desktop");
    expect(chat.messages[0]).toMatchObject({ status: "streaming", parts: [{ type: "approval", approvalId: "a1" }, { type: "text", text: "" }] });
    expect(chat.approvals[0].desktop).toEqual(desktop);
  });

  it("the active-runs list shows a run waiting for a desktop as working, with its turn when the API sends one", () => {
    const listed = withActiveRuns(start, "t1", [apiRun({ status: "waiting_desktop", localTurn: turn({ state: "working", startedAt: "2026-11-12T09:00:02Z" }) })]);
    expect(listed.runs[0]).toMatchObject({ status: "waiting_desktop", localTurn: { state: "working", startedAt: "2026-11-12T09:00:02Z" } });
    expect(only(listed)).toMatchObject({ id: "typing-r1", status: "streaming" });
    expect(withActiveRuns(start, "t1", [apiRun({ status: "waiting_desktop" })]).runs[0]).toMatchObject({ status: "waiting_desktop" });
  });

  describe("that waits and then carries on (ADR 0040)", () => {
    const MINUTE = 60_000;
    const limited = (at: string, patch: Partial<ApiLocalTurn> = {}) =>
      turnUpdated({ state: "waiting_limit", waitingReason: "limit", resumeAt: "2026-11-12T14:01:00Z", ...patch }, at);
    const working = (at: string) => turnUpdated({ state: "working" }, at);
    const queued = (at: string, patch: Partial<ApiLocalTurn> = {}) => turnUpdated({ state: "queued", ...patch }, at);
    const reply = (id = "m1", createdAt = "2026-11-12T14:05:00Z") =>
      event({ kind: "message_saved", data: { message: apiMessage(id, "Done.", { type: "bot", id: "b1" }, createdAt) } });

    it("waiting for a limit is not an end: the run and the words so far stay, and it goes on working", () => {
      const waiting = play(started, working("2026-11-12T09:00:07Z"), delta("Found two."), limited("2026-11-12T09:10:00Z"));
      expect(waiting.runs).toMatchObject([
        { status: "waiting_desktop", localTurn: { state: "waiting_limit", resumeAt: "2026-11-12T14:01:00Z", waitingSince: "2026-11-12T09:10:00Z" } },
      ]);
      expect(only(waiting)).toMatchObject({ id: "m1", status: "streaming", parts: [{ type: "text", text: "Found two." }] });

      const back = applyRunEvent(waiting, working("2026-11-12T14:01:20Z"));
      expect(back.runs[0].localTurn).toMatchObject({ state: "working" });
      expect(back.runs[0].localTurn?.resumeAt).toBeUndefined();
      expect(only(back).status).toBe("streaming");
    });

    it("so are a computer that goes quiet and a turn parked for an answer", () => {
      for (const [state, waitingReason] of [["interrupted", "lost"], ["parked", "approval"], ["parked", "teammate"]] as const) {
        const chat = play(started, working("2026-11-12T09:00:07Z"), turnUpdated({ state, waitingReason }, "2026-11-12T09:10:00Z"));
        expect(chat.runs[0]).toMatchObject({ status: "waiting_desktop", localTurn: { state, waitingReason } });
      }
    });

    it("the finished reply says once what it waited for, all its waits together", () => {
      const done = play(
        started, queued("2026-11-12T09:00:00Z"), queued("2026-11-12T09:05:00Z", { waitingReason: "offline" }), // away from the start
        working("2026-11-12T09:30:00Z"), limited("2026-11-12T10:00:00Z"), limited("2026-11-12T10:30:00Z", { waitingReason: "ask" }),
        queued("2026-11-12T14:01:00Z"), working("2026-11-12T14:01:10Z"),
        turnUpdated({ state: "succeeded" }, "2026-11-12T14:04:00Z"), reply(), reply("m2", "2026-11-12T14:06:00Z"),
      );
      const [first, second] = done.messages;
      expect(first.waited).toMatchObject({ waits: [{ reason: "offline", desktopName: "Ali's PC" }, { reason: "limit", agent: "claude-code" }], ms: (30 + 241) * MINUTE });
      expect(second).not.toHaveProperty("waited");
    });

    it("a turn that only passed through the queue, or waited for an answer, says nothing", () => {
      const done = play(
        started, queued("2026-11-12T09:00:00Z"), working("2026-11-12T09:00:40Z"), turnUpdated({ state: "parked", waitingReason: "approval" }, "2026-11-12T09:10:00Z"),
        working("2026-11-12T11:00:00Z"), turnUpdated({ state: "succeeded" }), reply(),
      );
      expect(done.messages[0]).not.toHaveProperty("waited");
    });

    it("whose limit it was comes from the message that started the run, when the API doesn't say", () => {
      const asked = toMessage(apiMessage("m0", "Find five", { type: "user", id: "u2" }, "2026-11-12T08:59:00Z"));
      const chat: ChatSlice = { ...start, messages: [asked], runs: [{ id: "r1", threadId: "t1", triggerMessageId: "m0" }] };
      const done = [started, working("2026-11-12T09:00:07Z"), limited("2026-11-12T09:10:00Z"), turnUpdated({ state: "succeeded" }, "2026-11-12T14:01:00Z"), reply()]
        .reduce(applyRunEvent, chat);
      expect(done.messages.at(-1)?.waited?.requesterId).toBe("u2");
    });

    it("switched to a provider's model, the run leaves the computer and the wait is over", () => {
      const waiting = play(started, working("2026-11-12T09:00:07Z"), limited("2026-11-12T09:10:00Z"));
      const resumed = applyRunEvent(waiting, { ...event({ kind: "run_resumed", data: { botId: "b1" } }), createdAt: "2026-11-12T09:15:00Z" } as ApiRunEvent);
      expect(resumed.runs[0]).toMatchObject({ status: "running", waited: { ms: 5 * MINUTE } });
      expect(resumed.runs[0].localTurn).toBeUndefined();
    });

    it("stopped just as it carries on, a late update doesn't bring it back", () => {
      const waiting = play(started, working("2026-11-12T09:00:07Z"), delta("Found two."), limited("2026-11-12T09:10:00Z"));
      const stopped = applyRunEvent(waiting, cancelled);
      expect(stopped.runs).toEqual([]);
      expect(applyRunEvent(stopped, queued("2026-11-12T14:01:00Z"))).toEqual(stopped);
      expect(applyRunEvent(stopped, working("2026-11-12T14:01:10Z")).runs).toEqual([]);
    });

    it("opened the next day, the list alone shows the wait with how far it got, and invents no start for it", () => {
      const plan = [{ step: "Read", status: "done" }, { step: "Write", status: "pending" }];
      const listed = withActiveRuns(start, "t1", [
        apiRun({ status: "waiting_desktop", triggerMessageId: "m0", localTurn: turn({ state: "waiting_limit", waitingReason: "limit", resumeAt: "2026-11-13T09:01:00Z", plan }) }),
      ]);
      expect(listed.runs[0]).toMatchObject({ status: "waiting_desktop", triggerMessageId: "m0", localTurn: { state: "waiting_limit", resumeAt: "2026-11-13T09:01:00Z" } });
      expect(listed.runs[0].localTurn?.waitingSince).toBeUndefined();
      expect(only(listed).parts?.[0]).toEqual({ type: "work-log", title: "Plan", items: [{ label: "Read", done: true }, { label: "Write", done: false }] });
      const done = [turnUpdated({ state: "succeeded" }, "2026-11-13T09:03:00Z"), reply()].reduce(applyRunEvent, listed);
      expect(done.messages.at(-1)?.waited).toMatchObject({ waits: [{ reason: "limit" }] });
      expect(done.messages.at(-1)?.waited?.ms).toBeUndefined();
    });

    it("seen by the list again, a wait keeps the start this page heard", () => {
      const waiting = play(started, working("2026-11-12T09:00:07Z"), limited("2026-11-12T09:10:00Z"));
      const again = withActiveRuns(waiting, "t1", [apiRun({ status: "waiting_desktop", localTurn: turn({ state: "waiting_limit", waitingReason: "limit" }) })]);
      expect(again.runs[0].localTurn?.waitingSince).toBe("2026-11-12T09:10:00Z");
    });

    it("messages written meanwhile are answered together, so the older ones weren't read in the middle of the work", () => {
      const mine = (id: string, at: string) => toMessage(apiMessage(id, "And this", { type: "user", id: "u1" }, at));
      const chat: ChatSlice = {
        ...start, messages: [mine("m5", "2026-11-12T10:00:00Z"), mine("m6", "2026-11-12T10:05:00Z"), mine("m7", "2026-11-12T10:06:00Z")],
        runs: [{ id: "r1", threadId: "t1", botId: "b1", triggerMessageId: "m6" }],
      };
      const read = ["m5", "m7"].map((messageId) => event({ kind: "message_read", data: { messageId } })).reduce(applyRunEvent, chat);
      expect(read.messages.map((m) => Boolean(m.readWhileWorking))).toEqual([false, false, true]);
    });
  });
});

describe("a reply that failed", () => {
  const failedWith = (code?: string) => event({ kind: "run_failed", data: { status: "failed", error: "No.", ...(code ? { code } : {}) } });

  it("keeps the codes the chat has a better offer for, and drops ones it doesn't know", () => {
    expect(play(started, failedWith("provider_no_credit")).messages[0].errorCode).toBe("provider_no_credit");
    expect(play(started, failedWith("something_new")).messages[0].errorCode).toBeUndefined();
    expect(play(started, failedWith()).messages[0]).toMatchObject({ error: "No.", stoppedRunId: "r1" });
  });

  it("tried again, thinks in place of its notice, with the steps the same run already took", () => {
    const step = event({ kind: "tool_started", data: { toolExecutionId: "x1", tool: "gmail.search", risk: "read", args: {} } });
    const chat = play(started, step, delta("Half an ans"), failedWith());
    const again = retryReply(chat, chat.messages[0], "r1");
    expect(only(again)).toMatchObject({ id: "typing-r1", status: "streaming", parts: [{ type: "tool-call", toolExecutionId: "x1" }, { type: "text", text: "" }] });
    expect(again.runs).toMatchObject([{ id: "r1", botId: "b1" }]);
    // Its words go on in it, whatever id the new reply has.
    const words = applyRunEvent(again, event({ kind: "message_delta", data: { messageId: "m2", botId: "b1", text: "Whole" } }));
    expect(only(words)).toMatchObject({ id: "m2", parts: [{ type: "tool-call" }, { type: "text", text: "Whole" }] });
  });

  it("tried again as a new run, keeps the lines of what was done", () => {
    const step = event({ kind: "tool_started", data: { toolExecutionId: "x1", tool: "gmail.search", risk: "read", args: {} } });
    const chat = play(started, step, delta("Half"), cancelled);
    expect(only(retryReply(chat, chat.messages[0], "r2")).parts).toMatchObject([{ type: "tool-call", toolExecutionId: "x1" }, { type: "text", text: "" }]);
  });

  it("a step it was in the middle of stops too, and says when it may have been done", () => {
    const running = (id: string, tool: string) => event({ kind: "tool_started", data: { toolExecutionId: id, tool, risk: "read", args: {} } });
    for (const end of [cancelled, failedWith()]) {
      const parts = play(started, running("x1", "gmail.search"), running("x2", "gmail.send"), end).messages[0].parts;
      expect(parts.filter((p) => p.type === "tool-call")).toMatchObject([{ toolExecutionId: "x1", status: "failed" }, { toolExecutionId: "x2", status: "unknown" }]);
    }
  });

  it("knows whose run it was, live and after a reload", () => {
    const theirs = event({ kind: "run_started", data: { botId: "b1", requesterId: "u2" } });
    expect(play(theirs, failedWith()).messages[0].requesterId).toBe("u2");
    expect(play(theirs, cancelled).messages[0].requesterId).toBe("u2");
  });

  it("tried again as a new run, starts clean, and never shows twice when the stream was faster", () => {
    const chat = play(started, delta("Half"), cancelled);
    expect(only(retryReply(chat, chat.messages[0], "r2"))).toMatchObject({ id: "typing-r2", parts: [{ type: "text", text: "" }] });
    const faster = applyRunEvent(chat, event({ kind: "run_started", runId: "r2", data: { botId: "b1" } }));
    expect(only(retryReply(faster, chat.messages[0], "r2"))).toMatchObject({ id: "typing-r2", status: "streaming" });
  });
});

describe("withUnansweredRuns (a chat that just opened)", () => {
  const run = (patch: Partial<ApiRun>): ApiRun => ({
    id: "r1", botId: "b1", threadId: "t1", triggerMessageId: "q1", replyMessageId: null, status: "failed", stepsUsed: 1, maxSteps: 25, maxSeconds: 900,
    error: "The model didn't answer.", errorCode: null, createdAt: "2026-11-12T09:00:00Z", startedAt: "2026-11-12T09:00:01Z", finishedAt: "2026-11-12T09:00:05Z", ...patch,
  });
  const asked = toMessage(apiMessage("q1", "Hi?", { type: "user", id: "u1" }, "2026-11-12T09:00:00Z"));
  const later = toMessage(apiMessage("q2", "Hello?", { type: "user", id: "u1" }, "2026-11-12T10:00:00Z"));
  const opened: ChatSlice = { ...start, runs: [], messages: [asked, later] };

  it("says what wasn't answered, where the reply would have been", () => {
    const chat = withUnansweredRuns(opened, "t1", [run({ errorCode: "no_model" }), run({ id: "r2", status: "cancelled", error: null, finishedAt: "2026-11-12T10:00:03Z" })]);
    expect(chat.messages.map((m) => m.id)).toEqual(["q1", "typing-r1", "q2", "typing-r2"]);
    expect(chat.messages[1]).toMatchObject({ status: "error", errorCode: "no_model", error: "The model didn't answer.", stoppedRunId: "r1" });
    expect(chat.messages[3]).toMatchObject({ status: "error", errorCode: "stopped", stoppedRunId: "r2" });
  });

  it("leaves out ones already shown, going again, or older than the messages shown", () => {
    const once = withUnansweredRuns(opened, "t1", [run({})]);
    expect(withUnansweredRuns(once, "t1", [run({})])).toBe(once);
    const going: ChatSlice = { ...opened, runs: [{ id: "r1", threadId: "t1" }] };
    expect(withUnansweredRuns(going, "t1", [run({})])).toBe(going);
    expect(withUnansweredRuns(opened, "t1", [run({})], later.createdAt)).toBe(opened);
  });
});
