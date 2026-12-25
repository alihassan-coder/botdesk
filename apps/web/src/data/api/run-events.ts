import { REPLY_ERROR_CODES, type Approval, type FollowUp, type Helper, type HelpersPart, type LocalTurn, type Message, type MessagePart, type ReplyErrorCode, type ReplyWait, type Thread, type ToolCallPart } from "../types";
import { addWait, isTurnOpen, notedWait, waitOf } from "@/lib/local-waits";
import { newerTaskChange, taskRank, withTaskChange, withTaskChangeIn, type TaskChange } from "@/lib/tasks";
import { staysInside } from "@/lib/tool-words";
import { asUtc, toApproval, toFollowUp, toLocalTurn, toMessage, toPart, toTaskChange, toThread } from "./map";
import type { ApiApproval, ApiRun, ApiRunEvent } from "./types";

/**
 * How a chat's live updates change what the web app shows. Pure, so it's easy to test;
 * store.ts feeds it every event from the chat's event stream.
 *
 * A reply goes like this: `run_started` (the bot is thinking), `message_delta`s (words
 * arrive), then `message_saved` (the finished reply) and `run_finished`. Or `run_failed`.
 *
 * Tools and approvals add to that. `tool_started` / `tool_finished` show as a line in the
 * reply ("Searched the inbox for “invoices”"). A risky call pauses the run with `approval_requested`
 * (its card goes into the reply), someone decides (`approval_decided`), and the run carries
 * on with `run_resumed`. A run that may have half done something stops with
 * `run_needs_attention` until a person stops it, or says whether it was done: the call's line
 * then gets its real `tool_finished`, and the run carries on (`run_resumed`, `after: "attention"`).
 *
 * Cards and tool lines sit above the reply's text in the order they arrived, which is the
 * order the saved reply has them too, so nothing jumps when the reply is saved.
 *
 * A chat that opens mid-reply replays the streaming (queued or running) runs' events from their
 * start (see `replayFrom` in withActiveRuns), so events can arrive twice. Every event is safe to apply
 * again except `message_delta`, which adds words: a run remembers the newest event id it has
 * seen, and a delta at or below it is skipped.
 *
 * Handoffs (ADR 0014): a bot hands Tasks to teammates. Its message holds one card per Task, and
 * `task_updated` (on the parent run) moves each card on: queued, working, then done, failed or
 * cancelled. The parent then pauses (`run_waiting_handoff`) while the teammates reply, one after
 * another, and resumes (`run_resumed` with `after: "tasks"`) to write its final answer as a new
 * message. A card never moves backwards, and the newest state of every Task is remembered
 * (`taskChanges`), so a card that arrives after its update still shows it.
 *
 * Follow-ups (ADR 0054): `follow-ups.set` shows as its card, not as a tool line, and `follow_up_updated`
 * says how each is now. A bot that came back, looked and found nothing new ends with `run_quiet`: the line
 * that said it came back and its unfinished reply go, and only the card remembers the check.
 *
 * A finished answer may be checked before it's saved (ADR 0041): `reply_check` says so, and with
 * "fixing" the bot writes its answer again, so the words so far go.
 *
 * Local agents (ADR 0033): a run whose model is a tool on a member's computer hands that desktop a
 * local turn and waits (`waiting_desktop`). To people the bot is working, so its reply keeps
 * streaming: words arrive as `message_delta`s from the desktop, steps as tool lines, and each
 * `local_turn_updated` moves the turn's chip on (queued, working with its last status, ended). The
 * tool's questions are approvals with `desktop` set: their cards show, but the run doesn't pause on
 * them (the desktop waits for the answer, and no `run_resumed` follows).
 *
 * A local turn may wait for hours and then carry on (ADR 0040): its plan's limit is reached, its
 * computer is away, or it needs an answer. The run stays `waiting_desktop` and the reply stays unfinished; the chat shows
 * the wait instead of the work. Each wait that ends is added to the run's `waited`, and the finished
 * reply takes it, so it can say once what it waited for. New messages to that bot wait too, and the
 * newest one's answer covers them all (`message_read` for the ones before it).
 */

/** A bot reply in progress. Known from the moment you send, so the Stop button can show. */
export interface ActiveRun {
  id: string;
  threadId: string;
  /** Known once the run has started. */
  botId?: string;
  /** The reply's id, known once its first words arrive. */
  messageId?: string;
  /**
   * Unset means running. A paused run waits for a decision, for a person to check on it, or for
   * the Tasks it handed off to end.
   */
  status?: "running" | "waiting_approval" | "needs_attention" | "waiting_handoff" | "waiting_desktop";
  /** A `waiting_desktop` run's turn on a member's computer, when known. */
  localTurn?: LocalTurn;
  /** The waits of its local turn that have ended (ADR 0040), until its reply is saved with them. */
  waited?: ReplyWait;
  /** Why it needs attention. */
  error?: string;
  /** It reached its limit with work left and goes on by itself (ADR 0054): the round it is in. Unset: its first. */
  round?: WorkRound;
  /** The Tasks a `waiting_handoff` run waits for, when the stream said (the active-runs list doesn't). */
  taskIds?: string[];
  /** The newest of its events this chat has applied (event ids only grow within a chat). */
  lastEventId?: number;
  /** The person's message that started it, when known: what Send now acts on (ADR 0022). */
  triggerMessageId?: string;
  /** The person it works for, when the API said. */
  requesterId?: string;
  /** It hasn't started yet: its message waits its turn behind the reply being written. */
  queued?: boolean;
  /** Send now was pressed: the bot working in the chat reads its message at its next step. */
  sendingNow?: boolean;
}

export interface WorkRound {
  number: number;
  of: number;
}

export interface ChatSlice {
  messages: Message[];
  threads: Thread[];
  runs: ActiveRun[];
  approvals: Approval[];
  /** Runs seen finish (newest last). A late or replayed event can't bring one back as paused. */
  endedRunIds?: string[];
  /** The newest state heard for each handed-off Task, by task id. */
  taskChanges?: Record<string, TaskChange>;
  followUps?: FollowUp[];
}

/** How many ended run ids to remember: enough for any replay after a reconnect. */
const ENDED_RUNS_KEPT = 200;

/** Stands in for a reply that has started but has no words yet: it shows as typing dots. */
export const typingId = (runId: string) => `typing-${runId}`;

export function applyRunEvent(chat: ChatSlice, event: ApiRunEvent): ChatSlice {
  const next = reduce(chat, event);
  return event.runId ? withLastEventId(next, event.runId, event.id) : next;
}

function reduce(chat: ChatSlice, event: ApiRunEvent): ChatSlice {
  const run = chat.runs.find((r) => r.id === event.runId);

  switch (event.kind) {
    case "message_saved": {
      const saved = toMessage(event.data.message);
      const streamed = chat.messages.find((m) => m.id === saved.id || (event.runId !== null && m.id === typingId(event.runId)));
      const merged = streamed ? { ...saved, parts: withToolLines(saved.parts, streamed.parts) } : saved;
      const message = withKnownWait(withKnownTasks(merged, streamed, chat.taskChanges), waitedBy(chat, run) ?? streamed?.waited);
      const messages = chat.messages.filter((m) => !event.runId || m.id !== typingId(event.runId));
      // Said once: the run's next message (if it writes one) doesn't repeat it.
      const runs = run?.waited ? chat.runs.map((r) => (r === run ? { ...r, waited: undefined } : r)) : chat.runs;
      return { ...chat, runs, messages: upsertMessage(messages, message), threads: withPreview(chat.threads, message) };
    }

    case "run_started": {
      if (!event.runId || hasEnded(chat, event.runId)) return chat; // a replay of a run that has ended
      const started: ActiveRun = {
        ...run, id: event.runId, threadId: event.threadId, botId: event.data.botId, queued: undefined, sendingNow: undefined,
        ...(event.data.requesterId ? { requesterId: event.data.requesterId } : {}),
      };
      const hasReply = chat.messages.some((m) => m.id === run?.messageId || m.id === typingId(event.runId!));
      const typing: Message = {
        id: typingId(event.runId), threadId: event.threadId, author: { type: "bot", id: event.data.botId },
        parts: [{ type: "text", text: "" }], status: "streaming", createdAt: asUtc(event.createdAt),
      };
      return { ...chat, runs: upsertRun(chat.runs, started), messages: hasReply ? chat.messages : [...chat.messages, typing] };
    }

    case "reply_check": {
      const { messageId, state } = event.data;
      if (run?.lastEventId !== undefined && event.id <= run.lastEventId) return chat; // a replay: words may have come since
      const messages = chat.messages.map((m): Message => {
        if (m.id !== messageId || m.status !== "streaming") return m;
        const parts = state === "fixing" ? m.parts.map((p) => (p.type === "text" ? { ...p, text: "" } : p)) : m.parts;
        return { ...m, checking: state, parts };
      });
      return { ...chat, messages };
    }

    case "message_delta": {
      const { messageId, botId, text } = event.data;
      // Words already added (a replay), or words for a reply that isn't being written: one that's
      // saved (its text is whole) or paused (a run resumes, which sets it streaming, before more words).
      if (run?.lastEventId !== undefined && event.id <= run.lastEventId) return chat;
      if (event.runId && hasEnded(chat, event.runId)) return chat;
      if (chat.messages.some((m) => m.id === messageId && m.status === "complete")) return chat;
      const placeholder = event.runId ? typingId(event.runId) : undefined;
      const existing = chat.messages.find((m) => m.id === messageId || m.id === placeholder);
      const reply: Message = existing
        ? { ...existing, id: messageId, status: "streaming", checking: undefined, parts: appendText(existing.parts, text) }
        : { id: messageId, threadId: event.threadId, author: { type: "bot", id: botId }, parts: [{ type: "text", text }], status: "streaming", createdAt: asUtc(event.createdAt) };
      const messages = existing ? chat.messages.map((m) => (m === existing ? reply : m)) : [...chat.messages, reply];
      const runs = event.runId ? upsertRun(chat.runs, { ...run, id: event.runId, threadId: event.threadId, botId, messageId }) : chat.runs;
      return { ...chat, messages, runs };
    }

    case "run_finished":
      if (!event.runId) return chat;
      return event.data.status === "cancelled" ? stopReply(chat, event.runId) : endRun(chat, event.runId);

    case "run_failed": {
      const runs = chat.runs.filter((r) => r.id !== event.runId);
      const endedRunIds = ended(chat, event.runId);
      const failed = event.runId ? replyOf(chat, event.runId) : undefined;
      if (failed) {
        const messages = chat.messages.map((m) => (m === failed ? { ...m, parts: endedSteps(m.parts), status: "error" as const, ...failure(event.data), ...whose(run), stoppedRunId: event.runId! } : m));
        return { ...chat, messages, runs, endedRunIds };
      }
      // The failure is all we heard of this reply (say, it never started): still say so.
      const botId = run?.botId;
      if (!botId || !event.runId) return { ...chat, runs, endedRunIds };
      const notice: Message = {
        id: typingId(event.runId), threadId: event.threadId, author: { type: "bot", id: botId },
        parts: [], status: "error", ...failure(event.data), ...whose(run), stoppedRunId: event.runId, createdAt: asUtc(event.createdAt),
      };
      return { ...chat, messages: [...chat.messages, notice], runs, endedRunIds };
    }

    case "tool_started": {
      const { toolExecutionId, tool, args } = event.data;
      const line: ToolCallPart = { type: "tool-call", toolExecutionId, tool, status: "running", ...shownArgs(tool, args) };
      return withRunCard(chat, event, run?.botId, line);
    }

    case "tool_finished": {
      const { toolExecutionId, tool, status, result, error } = event.data;
      const followUpId = tool === SET_FOLLOW_UP && status === "succeeded" ? idIn(result) : undefined;
      if (followUpId) return withRunCard(withoutStep(chat, event.runId, toolExecutionId), event, run?.botId, { type: "follow-up", followUpId });
      // The arguments came with its start: keep them on the finished line.
      const args = event.runId ? toolLineOf(chat, event.runId, toolExecutionId)?.args : undefined;
      const line: ToolCallPart = {
        type: "tool-call", toolExecutionId, tool, status, ...(error ? { error } : {}),
        ...(args ? { args } : {}), ...(showsResult(tool) && result !== undefined && result !== null ? { result } : {}),
      };
      return withRunCard(chat, event, run?.botId, line);
    }

    case "approval_requested": {
      const approval = fromEvent(chat, event.data.approval);
      const withCard = withRunCard({ ...chat, approvals: upsertApproval(chat.approvals, approval) }, event, approval.botId, {
        type: "approval", approvalId: approval.id,
      });
      // Already decided (a late or replayed event): show the card, but the run isn't waiting on it.
      // A local agent's question: the desktop waits for it, the run keeps waiting for the desktop.
      const stored = withCard.approvals.find((a) => a.id === approval.id);
      if (stored?.status !== "pending" || approval.desktop) return withCard;
      return pauseRun(withCard, event.runId, event.threadId, approval.botId, { status: "waiting_approval" });
    }

    case "approval_opinion":
    case "approval_decided":
      return { ...chat, approvals: upsertApproval(chat.approvals, fromEvent(chat, event.data.approval)) };

    case "run_resumed": {
      if (!event.runId || hasEnded(chat, event.runId)) return chat;
      const resumed: ActiveRun = {
        ...(run && leaveDesktop(run, event.createdAt)),
        id: event.runId, threadId: event.threadId, botId: event.data.botId, status: "running", error: undefined, taskIds: undefined,
      };
      if (event.data.after === "tasks") {
        // Already applied (a replay): the run may have written words since, so leave it be.
        if (run?.lastEventId !== undefined && event.id <= run.lastEventId) return chat;
        // The handoff message is finished; the final answer is a new message, so the run starts afresh.
        const typing: Message = {
          id: typingId(event.runId), threadId: event.threadId, author: { type: "bot", id: event.data.botId },
          parts: [{ type: "text", text: "" }], status: "streaming", createdAt: asUtc(event.createdAt),
        };
        const known = chat.messages.find((m) => m.id === typing.id);
        const messages = known ? chat.messages.map((m) => (m === known ? { ...m, status: "streaming" as const } : m)) : [...chat.messages, typing];
        return { ...chat, messages, runs: upsertRun(chat.runs, { ...resumed, messageId: undefined }) };
      }
      const reply = replyOf(chat, event.runId);
      const messages = chat.messages.map((m) => (m === reply ? { ...m, status: "streaming" as const } : m));
      return { ...chat, messages, runs: upsertRun(chat.runs, resumed) };
    }

    case "run_round": {
      if (!run) return chat; // a replay of a run that has ended
      return { ...chat, runs: upsertRun(chat.runs, { ...run, round: { number: event.data.round, of: event.data.of } }) };
    }

    case "plan_updated":
      // The bot's checklist, in its reply (one per reply: the newest replaces it).
      return withRunCard(chat, event, event.data.botId, toPart(event.data.part));

    case "helpers_updated":
      return withRunCard(chat, event, event.data.botId, helpersNow(chat, event.runId, event.data.id, event.data.helpers));

    case "run_needs_attention":
      return pauseRun(chat, event.runId, event.threadId, run?.botId, { status: "needs_attention", error: event.data.error });

    case "run_waiting_handoff":
      // Already applied (a replay): the run may have resumed since, so don't pause it again.
      if (run?.lastEventId !== undefined && event.id <= run.lastEventId) return chat;
      return pauseRun(chat, event.runId, event.threadId, run?.botId, { status: "waiting_handoff", error: undefined, taskIds: event.data.taskIds });

    case "task_updated": {
      const change = toTaskChange(event.data.task);
      const newest = newerTaskChange(chat.taskChanges?.[change.taskId], change);
      if (newest !== change) return chat; // older than what we know: a replay
      return { ...chat, messages: withTaskChangeIn(chat.messages, change), taskChanges: { ...chat.taskChanges, [change.taskId]: change } };
    }

    case "message_read": {
      const { messageId } = event.data;
      const index = chat.messages.findIndex((m) => m.id === messageId);
      // Older than the message being answered: they waited together and are answered together (ADR 0040),
      // so it wasn't read in the middle of the work.
      const isAnsweredTogether = index < chat.messages.findIndex((m) => m.id === run?.triggerMessageId);
      if (index === -1 || isAnsweredTogether) return chat;
      return { ...chat, messages: chat.messages.map((m) => (m.id === messageId ? { ...m, readWhileWorking: true } : m)) };
    }

    case "follow_up_updated":
      return { ...chat, followUps: upsertFollowUp(chat.followUps ?? [], toFollowUp(event.data.followUp)) };

    case "run_quiet": {
      if (!event.runId) return chat;
      const gone = new Set([event.data.messageId, typingId(event.runId), run?.messageId]);
      const messages = chat.messages.filter((m) => !gone.has(m.id));
      const threads = event.data.messageId ? withLastPreview(chat.threads, messages, event.threadId) : chat.threads;
      return { ...chat, messages, threads, runs: chat.runs.filter((r) => r.id !== event.runId), endedRunIds: ended(chat, event.runId) };
    }

    case "local_turn_updated": {
      const runId = event.data.runId ?? event.runId;
      if (!runId || hasEnded(chat, runId)) return chat;
      // Already applied (a replay): the turn may have moved on since, so don't move it back.
      if (run?.lastEventId !== undefined && event.id <= run.lastEventId) return chat;
      const turn = toLocalTurn(event.data.turn, run?.localTurn, event.createdAt);
      if (!isTurnOpen(turn.state)) {
        // Ended: the run carries on by itself (it saves the reply, or uses its backup), or its own event ends it.
        if (!run) return chat;
        return { ...chat, runs: upsertRun(chat.runs, leaveDesktop(run, event.createdAt)) };
      }
      return waitForDesktop(chat, runId, event.threadId, event.data.botId, turn, event.createdAt, event.createdAt);
    }

    case "thread_updated": {
      // A group's name or members changed. The count of what you haven't read is yours, so it stays.
      const changed = toThread(event.data.thread);
      return { ...chat, threads: chat.threads.map((t) => (t.id === changed.id ? { ...changed, unread: t.unread, pinned: t.pinned } : t)) };
    }

    default:
      return chat;
  }
}

/** Why a reply failed, with its code when the chat has something better to offer than trying again. */
function failure({ error, code }: { error?: string | null; code?: string | null }): Pick<Message, "error" | "errorCode"> {
  const errorCode = REPLY_ERROR_CODES.find((known): known is ReplyErrorCode => known === code);
  return { ...(error ? { error } : {}), ...(errorCode ? { errorCode } : {}) };
}

/**
 * The replies that never came, for a chat that just opened: a run that failed or was stopped saves no
 * message, so without this its question would just look ignored after a reload. Each gets a notice
 * where its reply would have been. `since`: the oldest message shown (older notices would float above it).
 */
export function withUnansweredRuns(chat: ChatSlice, threadId: string, unanswered: ApiRun[], since?: string): ChatSlice {
  const shown = new Set(chat.messages.map((m) => m.stoppedRunId));
  const missing = unanswered.filter((run) => {
    if (!run.finishedAt || shown.has(run.id) || chat.runs.some((r) => r.id === run.id)) return false;
    return since === undefined || Date.parse(asUtc(run.finishedAt)) >= Date.parse(since);
  });
  if (missing.length === 0) return chat;
  const notices = missing.map((run): Message => ({
    id: typingId(run.id), threadId, author: { type: "bot", id: run.botId }, parts: [], status: "error",
    ...failure({ error: run.error, code: run.status === "cancelled" ? "stopped" : run.errorCode }),
    ...whose(run), stoppedRunId: run.id, createdAt: asUtc(run.finishedAt!),
  }));
  const here = chat.messages.filter((m) => m.threadId === threadId);
  const writing = here.filter((m) => m.status === "streaming");
  const settled = [...here.filter((m) => m.status !== "streaming"), ...notices].sort((a, b) => Date.parse(a.createdAt) - Date.parse(b.createdAt));
  return { ...chat, messages: [...chat.messages.filter((m) => m.threadId !== threadId), ...settled, ...writing] };
}

/**
 * Approvals that arrived from the list when a chat opened. A reply still being written isn't
 * saved yet, so its cards would have nowhere to show: they go into a stand-in reply (the run's
 * typingId), which the run's next words take over.
 *
 * `activeRuns` (from the active-runs list, see withActiveRuns) says which runs are still going:
 * each of their cards shows, decided or not, and the runs' own status comes from that list.
 * Without it (the list failed), a pending approval's run counts as waiting, as a best guess.
 * Approvals already known as decided stay decided (see upsertApproval).
 */
export function withWaitingApprovals(chat: ChatSlice, approvals: Approval[], activeRuns?: ApiRun[]): ChatSlice {
  let next: ChatSlice = { ...chat, approvals: approvals.reduce(upsertApproval, chat.approvals) };
  const active = activeRuns && new Set(activeRuns.map((r) => r.id));
  for (const { id } of approvals) {
    const approval = next.approvals.find((a) => a.id === id)!;
    if (!approval.runId || hasEnded(next, approval.runId)) continue;
    if (active ? !active.has(approval.runId) : approval.status !== "pending") continue;
    const shown = next.messages.some((m) => m.parts.some((p) => p.type === "approval" && p.approvalId === approval.id));
    if (shown) continue;
    const event = { runId: approval.runId, threadId: approval.threadId, createdAt: approval.requestedAt };
    next = withRunCard(next, event, approval.botId, { type: "approval", approvalId: approval.id });
    // A local agent's question doesn't pause its run (see the top of this file).
    if (!active && !approval.desktop) next = pauseRun(next, approval.runId, approval.threadId, approval.botId, { status: "waiting_approval" });
  }
  return next;
}

/**
 * A chat that just opened, told which of its runs are still going (`GET /threads/{id}/runs?active=true`).
 * That list sets this chat's runs: a running one shows the bot thinking, a paused one waits for a
 * decision or for a person (the needs-attention notice: It was done, It wasn't done, Stop). Runs
 * we thought were going but aren't in it have ended, except ones the list may predate: one you
 * just started, or one heard on the stream after the list's `lastEventId`.
 *
 * The stream follows from the list's `replayFrom`, so it replays the running runs' events from
 * their start: their words so far and tool lines. A paused run isn't replayed (it may wait for
 * days): it's rebuilt from this list and the approvals list (its card), and its words come with
 * the saved reply. A run the stream has already applied events for is left to the stream.
 *
 * `unfollowed`: the chat has no stream (you left it while a bot was replying), and the list was
 * asked for after everything here. It has the last word: every run it doesn't list is over, one
 * you just sent included, and a listed run takes the list's status even if a stream knew it.
 */
export function withActiveRuns(
  chat: ChatSlice,
  threadId: string,
  apiRuns: ApiRun[],
  lastEventId?: number,
  { unfollowed = false }: { unfollowed?: boolean } = {},
): ChatSlice {
  const listed = new Set(apiRuns.map((r) => r.id));
  const justSent = (r: ActiveRun) => !unfollowed && r.botId === undefined && r.status === undefined;
  // Heard on the stream after the list was read: newer than the list (say, it started meanwhile).
  const newerThanList = (r: ActiveRun) => !unfollowed && lastEventId !== undefined && (r.lastEventId ?? 0) > lastEventId;
  const over = chat.runs.filter((r) => r.threadId === threadId && !listed.has(r.id) && !justSent(r) && !newerThanList(r));
  let next = over.reduce((c, r) => endRun(c, r.id), chat);
  for (const apiRun of apiRuns) {
    if (hasEnded(next, apiRun.id)) continue;
    // The stream already has this run, and it replays all the run's events (it follows from
    // `replayFrom`), so what it shows is at least as new as the list.
    if (!unfollowed && next.runs.find((r) => r.id === apiRun.id)?.lastEventId !== undefined) continue;
    if (apiRun.status === "waiting_desktop") {
      const startedAt = apiRun.startedAt ?? apiRun.createdAt;
      const before = next.runs.find((r) => r.id === apiRun.id)?.localTurn;
      // Queued: it has been since the run began. Any other wait began at a time the list doesn't say.
      const since = apiRun.localTurn?.state === "queued" ? startedAt : undefined;
      const turn = apiRun.localTurn ? toLocalTurn(apiRun.localTurn, before, since) : undefined;
      next = waitForDesktop(next, apiRun.id, threadId, apiRun.botId, turn, startedAt, undefined, apiRun.triggerMessageId ?? undefined);
      continue;
    }
    if (apiRun.status === "waiting_approval" || apiRun.status === "needs_attention" || apiRun.status === "waiting_handoff") {
      const error = apiRun.status === "needs_attention" ? (apiRun.error ?? undefined) : undefined;
      next = pauseRun(next, apiRun.id, threadId, apiRun.botId, { status: apiRun.status, error });
      continue;
    }
    const known = next.runs.find((r) => r.id === apiRun.id);
    const queued = apiRun.status === "queued";
    const running: ActiveRun = {
      ...(known && leaveDesktop(known)), id: apiRun.id, threadId, botId: apiRun.botId, status: undefined, error: undefined,
      triggerMessageId: apiRun.triggerMessageId ?? known?.triggerMessageId,
      queued: queued || undefined, sendingNow: queued ? known?.sendingNow : undefined,
      round: roundOf(apiRun) ?? known?.round,
    };
    next = { ...next, runs: upsertRun(next.runs, running) };
    if (apiRun.status === "running" && !replyOf(next, apiRun.id)) {
      const typing: Message = {
        id: typingId(apiRun.id), threadId, author: { type: "bot", id: apiRun.botId },
        parts: [{ type: "text", text: "" }], status: "streaming", createdAt: asUtc(apiRun.startedAt ?? apiRun.createdAt),
      };
      next = { ...next, messages: [...next.messages, typing] };
    }
  }
  const requesters = new Map(apiRuns.map((r) => [r.id, r.requesterId]));
  const unsaid = (r: ActiveRun) => !r.requesterId && !!requesters.get(r.id);
  if (!next.runs.some(unsaid)) return next;
  return { ...next, runs: next.runs.map((r) => (unsaid(r) ? { ...r, ...whose({ requesterId: requesters.get(r.id) }) } : r)) };
}

const roundOf = ({ round = 1, rounds }: ApiRun): WorkRound | undefined => (round > 1 && rounds ? { number: round, of: rounds } : undefined);

/** Whose run it was, for its notice: only they may set it going again. */
const whose = (run?: { requesterId?: string | null }): Pick<Message, "requesterId"> => (run?.requesterId ? { requesterId: run.requesterId } : {});

/** A run that ended takes no more steps: the one it was in the middle of stops spinning, and says it may have been done if that matters. */
const endedSteps = (parts: MessagePart[]): MessagePart[] =>
  parts.map((p): MessagePart => {
    if (p.type === "helpers") return { ...p, helpers: p.helpers.map(endedHelper) };
    return p.type === "tool-call" && p.status === "running" ? { ...p, status: staysInside(p.tool) ? "failed" : "unknown", error: STOPPED } : p;
  });

const STOPPED = "Stopped before it finished.";

const endedHelper = (helper: Helper): Helper =>
  helper.status === "working" ? { ...helper, status: "failed", now: undefined, error: STOPPED } : helper;

/** An event leaves out what's only yours to see (ADR 0041): keep what the API told you, until it says otherwise. */
function fromEvent(chat: ChatSlice, approval: ApiApproval): Approval {
  const known = chat.approvals.find((a) => a.id === approval.id);
  return {
    ...(known?.record ? { record: known.record } : {}),
    ...(known?.promotion ? { promotion: known.promotion } : {}),
    ...toApproval(approval),
  };
}

/**
 * Adds an approval (newest first), or replaces the one with its id in place. A decision is
 * final: an older "pending" copy (a slow list, a replayed event) never undoes it.
 */
export function upsertApproval(approvals: Approval[], approval: Approval): Approval[] {
  const known = approvals.find((a) => a.id === approval.id);
  if (!known) return [approval, ...approvals];
  if (known.status !== "pending" && approval.status === "pending") return approvals;
  return approvals.map((a) => (a.id === approval.id ? approval : a));
}

/** Adds the message, or replaces the one with its id in place, so the order stays put. */
export function upsertMessage(messages: Message[], message: Message): Message[] {
  const shown = messages.find((m) => m.id === message.id) ?? messages.find((m) => isBeingSent(m, message));
  return shown ? messages.map((m) => (m === shown ? message : m)) : [...messages, message];
}

/** Your own message, shown while it's being sent: the stream can bring the saved one before the
 *  answer to sending it does, and it must take its place, not stand beside it. */
function isBeingSent(shown: Message, saved: Message): boolean {
  return shown.id.startsWith("local-") && shown.status !== "error" && shown.threadId === saved.threadId
    && saved.author.type === "user" && shown.author.id === saved.author.id && wordsOf(shown) === wordsOf(saved);
}

const wordsOf = (message: Message) => message.parts.flatMap((p) => (p.type === "text" ? [p.text] : [])).join("\n");

/** A chat's row in the list shows its newest message. */
export function withPreview(threads: Thread[], message: Message): Thread[] {
  const text = message.parts.flatMap((p) => (p.type === "text" ? [p.text] : [])).join("\n");
  if (!text) return threads;
  return threads.map((t) =>
    t.id === message.threadId && Date.parse(message.createdAt) >= Date.parse(t.lastMessageAt)
      ? { ...t, lastMessageAt: message.createdAt, lastMessagePreview: text }
      : t,
  );
}

/** The chat's row goes back to its newest message that's left. */
function withLastPreview(threads: Thread[], messages: Message[], threadId: string): Thread[] {
  const last = messages.findLast((m) => m.threadId === threadId && m.status !== "streaming" && wordsOf(m) !== "");
  if (!last) return threads;
  return threads.map((t) => (t.id === threadId ? { ...t, lastMessageAt: last.createdAt, lastMessagePreview: wordsOf(last) } : t));
}

const SET_FOLLOW_UP = "follow-ups.set";

const idIn = (result: unknown) => {
  const id = typeof result === "object" && result !== null && "id" in result ? result.id : undefined;
  return typeof id === "string" ? id : undefined;
};

/** Without the line of this step: its card stands for it. */
function withoutStep(chat: ChatSlice, runId: string | null, toolExecutionId: string): ChatSlice {
  const reply = runId ? replyOf(chat, runId) : undefined;
  const isStep = (part: MessagePart) => part.type === "tool-call" && part.toolExecutionId === toolExecutionId;
  return { ...chat, messages: chat.messages.map((m) => (m === reply ? { ...m, parts: m.parts.filter((p) => !isStep(p)) } : m)) };
}

export function upsertFollowUp(followUps: FollowUp[], followUp: FollowUp): FollowUp[] {
  return followUps.some((f) => f.id === followUp.id) ? followUps.map((f) => (f.id === followUp.id ? followUp : f)) : [...followUps, followUp];
}

/** The run has ended: it stops being active, and its reply stops typing. */
function endRun(chat: ChatSlice, runId: string): ChatSlice {
  const run = chat.runs.find((r) => r.id === runId);
  // Stopped before any words: drop the dots (unless a card is there). Stopped mid-reply: keep what was written.
  const messages = chat.messages
    .filter((m) => m.id !== typingId(runId) || hasCards(m))
    .map((m) =>
      m.status === "streaming" && (m.id === run?.messageId || m.id === typingId(runId)) ? { ...m, status: "complete" as const } : m,
    );
  return { ...chat, messages, runs: chat.runs.filter((r) => r.id !== runId), endedRunIds: ended(chat, runId) };
}

/** Someone pressed Stop: what was written and done stays, and the reply says it was stopped. A run that hadn't started leaves nothing. */
function stopReply(chat: ChatSlice, runId: string): ChatSlice {
  const reply = replyOf(chat, runId);
  const run = chat.runs.find((r) => r.id === runId);
  const messages = chat.messages.map((m) =>
    m === reply ? { ...m, parts: endedSteps(m.parts), status: "error" as const, error: undefined, errorCode: "stopped" as const, ...whose(run), stoppedRunId: runId } : m,
  );
  return { ...chat, messages, runs: chat.runs.filter((r) => r.id !== runId), endedRunIds: ended(chat, runId) };
}

function withLastEventId(chat: ChatSlice, runId: string, eventId: number): ChatSlice {
  const run = chat.runs.find((r) => r.id === runId);
  if (!run || (run.lastEventId ?? 0) >= eventId) return chat;
  return { ...chat, runs: chat.runs.map((r) => (r === run ? { ...r, lastEventId: eventId } : r)) };
}

function upsertRun(runs: ActiveRun[], run: ActiveRun): ActiveRun[] {
  return runs.some((r) => r.id === run.id) ? runs.map((r) => (r.id === run.id ? run : r)) : [...runs, run];
}

function appendText(parts: Message["parts"], text: string): Message["parts"] {
  const last = parts.findLastIndex((p) => p.type === "text");
  if (last === -1) return [...parts, { type: "text", text }];
  return parts.map((p, i) => (i === last && p.type === "text" ? { ...p, text: p.text + text } : p));
}

/**
 * Continue was pressed on a reply that stopped at its limit, and the API queued its run again: the run
 * is going (not ended) and its reply streams on from where it stopped, as its next events say.
 */
export function continueStoppedRun(chat: ChatSlice, message: Message, runId: string): ChatSlice {
  const botId = message.author.type === "bot" ? message.author.id : undefined;
  const run: ActiveRun = {
    id: runId, threadId: message.threadId, botId, status: undefined, error: undefined,
    ...(message.id !== typingId(runId) ? { messageId: message.id } : {}),
  };
  const messages = chat.messages.map((m) =>
    m.id === message.id ? { ...m, status: "streaming" as const, error: undefined, errorCode: undefined, stoppedRunId: undefined } : m,
  );
  return { ...chat, messages, runs: upsertRun(chat.runs, run), endedRunIds: chat.endedRunIds?.filter((id) => id !== runId) };
}

/**
 * Try again was pressed on a reply that failed or was stopped, and the API has a run answering its message
 * again: `runId`, the same one or a new one. The notice becomes that run's reply, thinking, until its words
 * arrive. The lines of what was done so far stay either way: that happened.
 */
export function retryReply(chat: ChatSlice, message: Message, runId: string): ChatSlice {
  const botId = message.author.type === "bot" ? message.author.id : undefined;
  const keptCards = message.parts.filter((p) => p.type !== "text");
  const thinking: Message = {
    id: typingId(runId), threadId: message.threadId, author: message.author,
    parts: [...keptCards, { type: "text", text: "" }], status: "streaming", createdAt: message.createdAt,
  };
  // The stream may have brought the new run's reply already: then the notice just goes.
  const arrived = chat.messages.some((m) => m.id === thinking.id && m.id !== message.id);
  const messages = arrived ? chat.messages.filter((m) => m.id !== message.id) : chat.messages.map((m) => (m.id === message.id ? thinking : m));
  const run: ActiveRun = { ...chat.runs.find((r) => r.id === runId), id: runId, threadId: message.threadId, botId };
  return { ...chat, messages, runs: upsertRun(chat.runs, run), endedRunIds: chat.endedRunIds?.filter((id) => id !== runId) };
}

/** The reply a run is writing: the one with its words, or the stand-in before any arrive. */
function replyOf(chat: ChatSlice, runId: string): Message | undefined {
  const messageId = chat.runs.find((r) => r.id === runId)?.messageId;
  return chat.messages.find((m) => (messageId !== undefined && m.id === messageId) || m.id === typingId(runId));
}

const hasCards = (message: Message) => message.parts.some((p) => p.type === "approval" || p.type === "tool-call" || p.type === "helpers" || p.type === "follow-up");

/**
 * Puts a card (an approval, or a tool line) into the run's reply. A run we hadn't heard of
 * (the chat opened mid-run) gets a stand-in reply to hold it; a run that already finished doesn't.
 */
function withRunCard(
  chat: ChatSlice,
  event: { runId: string | null; threadId: string; createdAt: string },
  botId: string | undefined,
  card: MessagePart,
): ChatSlice {
  if (!event.runId) return chat;
  const reply = replyOf(chat, event.runId);
  if (reply) {
    return { ...chat, messages: chat.messages.map((m) => (m === reply ? { ...m, parts: putCard(m.parts, card) } : m)) };
  }
  if (!botId || hasEnded(chat, event.runId)) return chat; // a finished run's cards are in its saved reply
  const standIn: Message = {
    id: typingId(event.runId), threadId: event.threadId, author: { type: "bot", id: botId },
    parts: [card, { type: "text", text: "" }], status: "streaming", createdAt: asUtc(event.createdAt),
  };
  return { ...chat, messages: [...chat.messages, standIn] };
}

/** The same card again (same approval or tool call) replaces it; a new one goes above the text. */
function putCard(parts: MessagePart[], card: MessagePart): MessagePart[] {
  const at = parts.findIndex((p) => sameCard(p, card));
  if (at !== -1) return parts.map((p, i) => (i === at ? card : p));
  const firstText = parts.findIndex((p) => p.type === "text");
  return firstText === -1 ? [...parts, card] : [...parts.slice(0, firstText), card, ...parts.slice(firstText)];
}

function sameCard(a: MessagePart, b: MessagePart) {
  if (a.type === "approval" && b.type === "approval") return a.approvalId === b.approvalId;
  if (a.type === "tool-call" && b.type === "tool-call") return a.toolExecutionId === b.toolExecutionId;
  if (a.type === "helpers" && b.type === "helpers") return a.id === b.id;
  if (a.type === "follow-up" && b.type === "follow-up") return a.followUpId === b.followUpId;
  if (a.type === "work-log" && b.type === "work-log") return true; // a reply has one plan
  return false;
}

/**
 * The saved reply has its tool lines, in the order they showed live, so it's used as it is.
 * A reply saved by an older API has none: keep the ones we showed, after its approval cards.
 */
function withToolLines(saved: MessagePart[], streamed: MessagePart[]): MessagePart[] {
  const lines = streamed.filter((p) => p.type === "tool-call");
  if (lines.length === 0) return saved;
  if (saved.some((p) => p.type === "tool-call")) return saved.map((p) => withShownDetail(p, lines));
  return [...saved.filter((p) => p.type === "approval"), ...lines, ...saved.filter((p) => p.type !== "approval")];
}

/** Cloud computer tools' lines keep what they ran and what came back, which their cards show (ADR 0020). */
const showsResult = (tool: string) => tool.startsWith("computer.");

/** What any other tool's line says it was about. The API keeps the same ones in the saved reply (`telling_args`). */
const TELLING_ARGS = ["query", "url", "path", "title", "name"];

function shownArgs(tool: string, args: Record<string, unknown> | undefined): Pick<ToolCallPart, "args"> {
  if (!args) return {};
  if (showsResult(tool)) return { args };
  const told = Object.entries(args).filter(([key, value]) => TELLING_ARGS.includes(key) && typeof value === "string");
  return told.length > 0 ? { args: Object.fromEntries(told) } : {};
}

/** A saved line that lacks the arguments or result shown live keeps the live ones. */
function withShownDetail(part: MessagePart, streamed: ToolCallPart[]): MessagePart {
  if (part.type !== "tool-call" || (part.args && part.result !== undefined)) return part;
  const shown = streamed.find((p) => p.toolExecutionId === part.toolExecutionId);
  if (!shown || (!shown.args && shown.result === undefined)) return part;
  return { ...part, ...(!part.args && shown.args ? { args: shown.args } : {}), ...(part.result === undefined && shown.result !== undefined ? { result: shown.result } : {}) };
}

/** The run's helpers as they are now: an event has only the ones that changed. */
function helpersNow(chat: ChatSlice, runId: string | null, id: string, changed: Helper[]): HelpersPart {
  const parts = (runId && replyOf(chat, runId)?.parts) || [];
  const shown = parts.find((p) => p.type === "helpers" && p.id === id);
  const byPlace = new Map((shown?.type === "helpers" ? shown.helpers : []).map((h) => [h.n, h]));
  for (const helper of changed) byPlace.set(helper.n, helper);
  return { type: "helpers", id, helpers: [...byPlace.values()].sort((a, b) => a.n - b.n) };
}

/** The tool line for this call in the run's reply, if it's shown yet. */
function toolLineOf(chat: ChatSlice, runId: string, toolExecutionId: string): ToolCallPart | undefined {
  const part = replyOf(chat, runId)?.parts.find((p) => p.type === "tool-call" && p.toolExecutionId === toolExecutionId);
  return part?.type === "tool-call" ? part : undefined;
}

/**
 * A saved message's handoff cards, each at its newest known state: the one an update already
 * brought (it can arrive before the card), or the one shown before (a replayed save is older).
 */
function withKnownTasks(message: Message, shown: Message | undefined, known: ChatSlice["taskChanges"]): Message {
  if (!message.parts.some((p) => p.type === "handoff")) return message;
  const parts = message.parts.map((part) => {
    if (part.type !== "handoff") return part;
    const before = shown?.parts.find((p) => p.type === "handoff" && p.taskId === part.taskId);
    const withShown = before?.type === "handoff" && taskRank(before.status) > taskRank(part.status) ? before : part;
    const change = known?.[part.taskId];
    return change ? withTaskChange(withShown, change) : withShown;
  });
  return { ...message, parts };
}

function hasEnded(chat: ChatSlice, runId: string): boolean {
  return chat.endedRunIds?.includes(runId) ?? false;
}

function ended(chat: ChatSlice, runId: string | null): string[] | undefined {
  if (!runId || hasEnded(chat, runId)) return chat.endedRunIds;
  return [...(chat.endedRunIds ?? []), runId].slice(-ENDED_RUNS_KEPT);
}

/**
 * A run waiting for a member's desktop: the bot is working there, so it shows working (a stand-in
 * reply until its first words) with the turn's chip, or what the turn waits for (ADR 0040). Not a
 * pause: the reply keeps streaming. `at` dates the stand-in; `changedAt` is when the turn came to be
 * as it is now, when known.
 */
function waitForDesktop(
  chat: ChatSlice,
  runId: string,
  threadId: string,
  botId: string,
  turn: LocalTurn | undefined,
  at: string,
  changedAt?: string,
  triggerMessageId?: string,
): ChatSlice {
  const run = chat.runs.find((r) => r.id === runId);
  const waiting: ActiveRun = {
    ...run, id: runId, threadId, botId, status: "waiting_desktop", error: undefined, queued: undefined, sendingNow: undefined,
    ...(turn ? withTurn(run, turn, changedAt) : {}),
    triggerMessageId: triggerMessageId ?? run?.triggerMessageId,
  };
  const runs = upsertRun(chat.runs, waiting);
  if (replyOf({ ...chat, runs }, runId)) return { ...chat, runs };
  const typing: Message = {
    id: typingId(runId), threadId, author: { type: "bot", id: botId }, status: "streaming", createdAt: asUtc(at),
    // Opened in the middle of a wait, its steps so far aren't replayed: the turn's own plan says how far it got.
    parts: [...(waitOf(turn) && turn?.plan?.length ? [planCard(turn.plan)] : []), { type: "text", text: "" }],
  };
  return { ...chat, runs, messages: [...chat.messages, typing] };
}

/** The agent's plan as the reply's checklist: the same card `plan_updated` brings. */
const planCard = (plan: NonNullable<LocalTurn["plan"]>): MessagePart => ({
  type: "work-log", title: "Plan", items: plan.map(({ step, done }) => ({ label: step, done })),
});

/**
 * A run's turn moves on. When that ends a wait (its limit reset, its computer came back, another
 * model took over), the wait is added to what the run has waited for. Without the moment it ended
 * (`at`; you had left the chat), a limit's own agent going on again means it lasted until its reset.
 * Exported for the demo.
 */
export function withTurn(run: ActiveRun | undefined, turn: LocalTurn | undefined, at?: string): Pick<ActiveRun, "localTurn" | "waited"> {
  const before = run?.localTurn;
  if (!before || notedWait(before) === notedWait(turn)) return { localTurn: turn, waited: run?.waited };
  const endedAt = at ? asUtc(at) : turn?.id === before.id && turn.agent === before.agent ? before.resumeAt : undefined;
  const ms = before.waitingSince && endedAt ? Date.parse(endedAt) - Date.parse(before.waitingSince) : undefined;
  return { localTurn: turn, waited: addWait(run?.waited, before, ms !== undefined && ms >= 0 ? ms : undefined) };
}

/** The run's local turn is over: it carries on without the desktop. */
function leaveDesktop(run: ActiveRun, at?: string): ActiveRun {
  return { ...run, ...withTurn(run, undefined, at), status: run.status === "waiting_desktop" ? "running" : run.status };
}

/** What a run waited for, and for whom: the person whose message started it, when the API didn't say. */
function waitedBy(chat: ChatSlice, run: ActiveRun | undefined): ReplyWait | undefined {
  if (!run?.waited || run.waited.requesterId) return run?.waited;
  const asked = chat.messages.find((m) => m.id === run.triggerMessageId)?.author;
  return asked?.type === "user" ? { ...run.waited, requesterId: asked.id } : run.waited;
}

/** What a bot's reply waited for, when its run ended while nobody followed the chat. */
export interface UnheardWait {
  botId: string;
  /** The reply, when some of it was written here before. */
  messageId?: string;
  waited: ReplyWait;
}

/**
 * The waits of a chat's runs that ended unheard: known here, and no longer in the API's list. A wait can
 * last hours, so most people have left the chat by then. When it ended isn't known, so neither is how long it took.
 */
export function unheardWaits(chat: ChatSlice, threadId: string, listed: ApiRun[]): UnheardWait[] {
  return chat.runs.flatMap((run) => {
    if (run.threadId !== threadId || !run.botId || listed.some((r) => r.id === run.id)) return [];
    const { waited } = withTurn(run, undefined);
    return waited ? [{ botId: run.botId, messageId: run.messageId, waited: waitedBy(chat, { ...run, waited })! }] : [];
  });
}

/** A page of messages with those waits on their replies: the one begun here, else the bot's first that's new here. */
export function withUnheardWaits(page: Message[], known: Message[], waits: UnheardWait[]): Message[] {
  return waits.reduce((messages, { botId, messageId, waited }) => {
    const reply =
      messages.find((m) => m.id === messageId) ??
      messages.find((m) => m.author.id === botId && m.status === "complete" && !known.some((k) => k.id === m.id));
    return messages.map((m) => (m === reply ? withKnownWait(m, waited) : m));
  }, page);
}

/** A reply with what it waited for, unless the API already said. */
export const withKnownWait = (message: Message, waited: ReplyWait | undefined): Message =>
  waited && !message.waited && message.author.type === "bot" ? { ...message, waited } : message;

/**
 * A paused run stays active (Stop still works) but isn't typing, so its reply stops "streaming".
 * A run already seen finish stays finished.
 */
function pauseRun(
  chat: ChatSlice,
  runId: string | null,
  threadId: string,
  botId: string | undefined,
  pause: Pick<ActiveRun, "status" | "error" | "taskIds">,
): ChatSlice {
  if (!runId || hasEnded(chat, runId)) return chat;
  const run = chat.runs.find((r) => r.id === runId);
  const paused: ActiveRun = { ...run, id: runId, threadId, ...(botId ? { botId } : {}), ...pause };
  const reply = replyOf(chat, runId);
  const messages = chat.messages.map((m) => (m === reply ? { ...m, status: "complete" as const } : m));
  return { ...chat, messages, runs: upsertRun(chat.runs, paused) };
}
