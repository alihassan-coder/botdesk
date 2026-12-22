import type { Approval, LocalTurn, LocalWaitReason, Message } from "../types";
import type { ActiveRun } from "../api/run-events";

/**
 * MOCK DATA: bots that wait and then carry on (ADR 0040). Talent Scout works through Claude Code on
 * Ali's PC, and Ali's Claude limit was reached in the middle of its work: that chat shows the wait.
 * An answer further up in it waited too. Only src/data/store.ts imports this, and plays it on timers.
 *
 * A message to a bot on Ali's PC plays each case (`demoWaitFor`). These words in it start one:
 * "limit", "unknown limit", "third limit" (it asks), "offline", "quiet", "ask me" (an approval), "teammate".
 */

export const threadId = "t_talent";
export const runId = "mock-run-talent";
const requesterId = "u_me";

const STEPS = [
  "Read the five profiles you liked",
  "Search for people like them",
  "Check who is open to remote work",
  "Drop anyone we contacted this year",
  "Write a line on each",
];
const planWith = (done: number) => STEPS.map((step, i) => ({ step, done: i < done }));
const planCard = (done: number) => ({
  type: "work-log" as const, title: "Plan", items: planWith(done).map((s, i) => ({ label: s.step, done: s.done, active: i === done })),
});

/** The run that waits. Its reset time is a real one, so the store fills it in when the chat opens. */
export const run: ActiveRun = {
  id: runId, threadId, botId: "b_talent", messageId: "m42", triggerMessageId: "m41", status: "waiting_desktop",
  localTurn: {
    id: "mock-turn-talent", state: "waiting_limit", waitingReason: "limit", desktopId: "dk_ali_pc", desktopName: "Ali's PC",
    agent: "claude-code", agentName: "Claude Code", model: "opus", plan: planWith(2), requesterId,
  },
};

/** The chat from the question on: the reply isn't finished, and holds what's done so far. */
export const messages = (at: string, repliedAt: string): Message[] => [
  { id: "m41", threadId, author: { type: "user", id: requesterId }, createdAt: at, parts: [{ type: "text", text: question }] },
  { id: "m42", threadId, author: { type: "bot", id: "b_talent" }, createdAt: repliedAt, status: "streaming", parts: [planCard(2)] },
];

export const question = "These are good. Find five more like them, open to remote work.";

/** What the finished reply above says it waited for. */
export const waited: Message["waited"] = {
  waits: [{ reason: "limit", agent: "claude-code", agentName: "Claude Code", desktopName: "Ali's PC" }], ms: 130 * 60_000, requesterId,
};

/** The reply once it carries on, with every step ticked. */
export const answer =
  "Five more, all open to remote work:\n\n1. **Nadia Rahman**: staff engineer, led a move to TypeScript across 40 services.\n2. **Jonas Weber**: maintains two open-source build tools.\n3. **Priya Nair**: platform lead, writes clearly about type safety.\n4. **Mateo Silva**: rebuilt a design system used by six teams.\n5. **Hana Sato**: full stack, ex-founder.\n\nI left out two people you contacted in March.";
export const finishedPlan = planCard(STEPS.length);

/** A wait the demo plays in the middle of a bot's work on Ali's PC, or before it ("offline"). */
export interface DemoWait {
  reason: LocalWaitReason;
  turn: Pick<LocalTurn, "state" | "waitingReason">;
  /** How long it lasts here, unless a person or a teammate ends it. */
  ms: number;
  /** Nobody said when the limit resets. */
  unknownReset?: boolean;
}

const LIMIT: DemoWait = { reason: "limit", turn: { state: "waiting_limit", waitingReason: "limit" }, ms: 120_000 };
const WAITS: [RegExp, DemoWait][] = [
  [/\bunknown limit\b/i, { ...LIMIT, unknownReset: true }],
  [/\bthird limit\b/i, { ...LIMIT, reason: "ask", turn: { state: "waiting_limit", waitingReason: "ask" } }],
  [/\blimit\b/i, LIMIT],
  [/\boffline\b/i, { reason: "offline", turn: { state: "queued", waitingReason: "offline" }, ms: 65_000 }],
  [/\bquiet\b/i, { reason: "lost", turn: { state: "interrupted", waitingReason: "lost" }, ms: 65_000 }],
  [/\bask me\b/i, { reason: "approval", turn: { state: "parked", waitingReason: "approval" }, ms: 0 }],
  [/\bteammate\b/i, { reason: "teammate", turn: { state: "parked", waitingReason: "teammate" }, ms: 0 }],
];

/** What the agent asks before it goes on ("ask me"). */
export const approval: Pick<Approval, "riskClass" | "title" | "summary" | "preview"> = {
  riskClass: "write-external", title: "Run a command", summary: "Install the packages the notes script needs.",
  preview: [{ label: "Command", value: "npm install" }],
};

/** What it hands over, and the teammate's answer ("teammate"). */
export const handoff = {
  toBotId: "b_sales", task: "Which three customers asked for the summary first?",
  reply: "Acme, Globex and Initech, in that order. Acme needs it by Thursday.",
};

/** The wait a message asks the demo to play, if any. */
export const demoWaitFor = (text: string): DemoWait | undefined => WAITS.find(([asks]) => asks.test(text))?.[1];
