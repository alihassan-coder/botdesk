import type { LocalTurn, LocalTurnState, LocalWaitReason, ReplyWait } from "@/data/types";
import { whenWords } from "./days";

/*
 * A local turn that waits and then carries on (ADR 0040), in words: its plan's limit is reached, its
 * computer is away, or that computer went quiet in the middle. Pure: callers pass `now` in.
 */

const OPEN_STATES: readonly LocalTurnState[] = ["queued", "working", "waiting_limit", "interrupted"];
const REASONS: readonly unknown[] = ["limit", "offline", "lost"] satisfies LocalWaitReason[];

/** Still going, or waiting to go on: its run hasn't ended. */
export const isTurnOpen = (state: LocalTurnState): boolean => OPEN_STATES.includes(state);

export const isWaitReason = (value: unknown): value is LocalWaitReason => REASONS.includes(value);

/**
 * What a turn waits for, or undefined while it works or is only about to start. In the queue it's a
 * wait worth telling once the server says the computer is away; until then it's a matter of seconds.
 */
export function waitOf(turn: LocalTurn | undefined): LocalWaitReason | undefined {
  if (turn?.state === "waiting_limit") return "limit";
  if (turn?.state === "interrupted") return "lost";
  return turn?.state === "queued" && turn.waitingReason === "offline" ? "offline" : undefined;
}

type WaitedFor = Pick<LocalTurn, "agent" | "agentName" | "desktopName">;

/** People know the plan as Claude; the program is Claude Code. */
const planName = ({ agent, agentName }: WaitedFor) => (agent === "claude-code" ? "Claude" : agentName);

/** "your Claude limit", "Ali's PC". `whose`: "your", "Sara's", or nothing when it isn't known. */
export function waitedThing(reason: LocalWaitReason, turn: WaitedFor, whose: string | undefined): string {
  return reason === "limit" ? `${whose ?? "the"} ${planName(turn)} limit` : turn.desktopName;
}

/** A turn goes back in the queue this long after its limit resets (the contract), so the limit is really over. */
const RESET_MARGIN_MS = 60_000;
/** Past its time by this much, "in a moment" would no longer be true. */
const OVERDUE_MS = 10 * 60_000;

export interface WaitingWords {
  /** What it waits for. */
  title: string;
  /** What happens next, and when. */
  next: string;
  /** That what's done so far is safe. */
  kept: string;
}

/**
 * The waiting line's words, true at `now` (null: not known yet, on the server): before the reset, once it
 * has passed and nothing has come yet, and much later.
 */
export function waitingWords(
  turn: LocalTurn,
  { whose, handle, now, hasWork, timeZone }: { whose?: string; handle?: string; now: number | null; hasWork: boolean; timeZone?: string },
): WaitingWords {
  const reason = waitOf(turn) ?? "offline";
  const bot = handle ? `@${handle}` : "The bot";
  const kept = keptWords(turn, reason, hasWork);
  if (reason === "lost") return { title: `${turn.desktopName} went quiet.`, next: `${bot} carries on when it's back.`, kept };
  if (reason === "offline") return { title: `Waiting for ${turn.desktopName}.`, next: `${bot} ${hasWork ? "carries on" : "starts"} when it's back.`, kept };

  const limit = capitalized(waitedThing("limit", turn, whose));
  if (!turn.resumeAt) return { title: `${limit} is reached.`, next: `${bot} tries again every hour.`, kept };
  if (now === null) return { title: `${limit} is reached.`, next: `${bot} carries on when it resets.`, kept };
  const resetsAt = Date.parse(turn.resumeAt) - RESET_MARGIN_MS;
  const when = whenWords(new Date(resetsAt).toISOString(), now, timeZone);
  if (now < resetsAt) return { title: `${limit} resets ${when}.`, next: `${bot} carries on then.`, kept };
  if (now < resetsAt + OVERDUE_MS) return { title: `${limit} has reset.`, next: `${bot} carries on in a moment.`, kept };
  return { title: `${limit} reset ${when}.`, next: `${bot} hasn't started again yet.`, kept };
}

function keptWords(turn: LocalTurn, reason: LocalWaitReason, hasWork: boolean): string {
  const done = turn.plan?.filter((s) => s.done).length ?? 0;
  if (done > 0) return `${done} of ${turn.plan!.length} steps done and kept.`;
  // It can only wait for a computer it never reached without having done anything.
  return hasWork || reason !== "offline" ? "What it did so far is kept." : "The request is kept.";
}

/** A wait that ended, added to what the reply waited for before. `ms` unknown makes the whole time unknown. */
export function addWait(before: ReplyWait | undefined, reason: LocalWaitReason, turn: LocalTurn, ms: number | undefined): ReplyWait {
  const { agent, agentName, desktopName } = turn;
  const known = before?.waits.some((w) => w.reason === reason && w.agent === agent && w.desktopName === desktopName);
  const waits = known ? before!.waits : [...(before?.waits ?? []), { reason, agent, agentName, desktopName }];
  const total = before ? (before.ms === undefined || ms === undefined ? undefined : before.ms + ms) : ms;
  const requesterId = before?.requesterId ?? turn.requesterId;
  return { waits, ...(total === undefined ? {} : { ms: total }), ...(requesterId ? { requesterId } : {}) };
}

/** "Waited 2 h 10 min for your Claude limit and Ali's PC", or undefined for a wait too short to mention. */
export function waitedWords({ waits, ms }: ReplyWait, whose: string | undefined): string | undefined {
  const things = [...new Set(waits.map((w) => waitedThing(w.reason, w, whose)))];
  const list = things.length < 2 ? things.join("") : `${things.slice(0, -1).join(", ")} and ${things.at(-1)}`;
  if (ms === undefined) return `Waited for ${list}`;
  const time = formatWaited(ms);
  return time && `Waited ${time} for ${list}`;
}

/** "10 min", "2 h 10 min", "3 h", "1 day 2 h"; undefined under a minute. */
export function formatWaited(ms: number): string | undefined {
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 1) return undefined;
  const hours = Math.floor(minutes / 60);
  const days = Math.floor(hours / 24);
  if (days > 0) return joined(`${days} ${days === 1 ? "day" : "days"}`, hours % 24, "h");
  return hours > 0 ? joined(`${hours} h`, minutes % 60, "min") : `${minutes} min`;
}

const joined = (first: string, rest: number, unit: string) => (rest > 0 ? `${first} ${rest} ${unit}` : first);
const capitalized = (words: string) => words.charAt(0).toUpperCase() + words.slice(1);
