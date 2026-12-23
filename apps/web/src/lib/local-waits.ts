import type { LocalTurn, LocalTurnState, LocalWaitReason, ReplyWait } from "@/data/types";
import { whenWords } from "./days";

/*
 * A local turn that waits and then carries on (ADR 0040), in words: its plan's limit is reached, its
 * computer is away or went quiet, or it waits for a person, a teammate or an approved action. Pure: callers
 * pass `now` in.
 */

const OPEN_STATES: readonly LocalTurnState[] = ["queued", "working", "waiting_limit", "interrupted", "parked"];
const REASONS: readonly unknown[] = ["limit", "ask", "offline", "lost", "approval", "teammate", "call"] satisfies LocalWaitReason[];

/** Still going, or waiting to go on: its run hasn't ended. */
export const isTurnOpen = (state: LocalTurnState): boolean => OPEN_STATES.includes(state);

export const isWaitReason = (value: unknown): value is LocalWaitReason => REASONS.includes(value);

/**
 * What a turn waits for, or undefined while it works or is only about to start. In the queue it's a
 * wait worth telling once the server says the computer is away; until then it's a matter of seconds.
 */
export function waitOf(turn: LocalTurn | undefined): LocalWaitReason | undefined {
  switch (turn?.state) {
    case "waiting_limit":
      return turn.waitingReason === "ask" ? "ask" : "limit";
    case "interrupted":
      return "lost";
    case "parked":
      return turn.waitingReason === "teammate" || turn.waitingReason === "call" ? turn.waitingReason : "approval";
    case "queued":
      return turn.waitingReason === "offline" ? "offline" : undefined;
  }
}

/**
 * A wait the finished reply mentions. Not one for your answer, a teammate or an approved action: their
 * cards in the chat already say when that was.
 */
export function notedWait(turn: LocalTurn | undefined): ReplyWait["waits"][number]["reason"] | undefined {
  const reason = waitOf(turn);
  if (reason === "ask") return "limit";
  return reason === "approval" || reason === "teammate" || reason === "call" ? undefined : reason;
}

/** Who asked for the work, as far as this page knows: a local turn runs on their computer and their plan. */
export interface Requester {
  isYou: boolean;
  /** "Sara"; missing when it isn't known. */
  name?: string;
}

/** "your", "Sara's", or `unknown`. */
const possessive = (who: Requester, unknown: string) => (who.isYou ? "your" : who.name ? `${who.name}'s` : unknown);

type WaitedFor = Pick<LocalTurn, "agent" | "agentName" | "desktopName">;

/** People know the plan as Claude; the program is Claude Code. */
const planName = ({ agent, agentName }: WaitedFor) => (agent === "claude-code" ? "Claude" : agentName);

/** "your Claude limit", or the computer's name. */
export function waitedThing(reason: "limit" | "offline" | "lost", turn: WaitedFor, who: Requester): string {
  return reason === "limit" ? `${possessive(who, "the")} ${planName(turn)} limit` : turn.desktopName;
}

/** A turn goes back in the queue this long after its limit resets (the contract), so the limit is really over. */
const RESET_MARGIN_MS = 60_000;
/** Past its time by this much, "in a moment" would no longer be true. */
const OVERDUE_MS = 10 * 60_000;
/** A turn asks before it takes another window of a plan when it met the limit this often, and each time after (the contract). */
const LIMITS_BEFORE_ASKING = 3;

export interface WaitingWords {
  /** What it waits for. */
  title: string;
  /** What happens next, and when. */
  next: string;
  /** That what's done so far is safe. */
  kept: string;
}

interface Reader {
  who: Requester;
  /** The bot's, without the @. */
  handle?: string;
  /** Null until the browser's clock is known (on the server). */
  now: number | null;
  /** Something is in the reply already. */
  hasWork: boolean;
  /** Whom a `teammate` wait is for: their handles. */
  teammates?: string[];
  timeZone?: string;
}

/** The waiting line's words, true at `now`. */
export function waitingWords(turn: LocalTurn, reader: Reader): WaitingWords {
  const reason = waitOf(turn) ?? "offline";
  return { ...reasonWords(turn, reason, reader), kept: keptWords(turn, reason, reader.hasWork) };
}

function reasonWords(turn: LocalTurn, reason: LocalWaitReason, reader: Reader): Pick<WaitingWords, "title" | "next"> {
  const { who, handle, hasWork, teammates = [] } = reader;
  const bot = handle ? `@${handle}` : "The bot";
  switch (reason) {
    case "limit":
      return limitWords(turn, bot, reader);
    case "ask":
      return { title: `This has used ${waitedThing("limit", turn, who)} ${turn.limitsUsed ?? LIMITS_BEFORE_ASKING} times.`, next: askWords(turn, handle, reader) };
    case "offline":
      return { title: `Waiting for ${turn.desktopName}.`, next: `${bot} ${hasWork ? "carries on" : "starts"} when it's back.` };
    case "lost":
      return { title: `${turn.desktopName} went quiet.`, next: `${bot} carries on when it's back.` };
    case "approval":
      return { title: `Waiting for ${possessive(who, "an")} answer.`, next: `${bot} carries on after that.` };
    case "teammate":
      return { title: `Waiting for ${listOf(teammates.map((t) => `@${t}`)) || "its teammates"}.`, next: `${bot} carries on when they've finished.` };
    case "call":
      return { title: "Doing what was approved.", next: `${bot} carries on after that.` };
  }
}

/** Before the reset, once it has passed and nothing has come yet, and much later. */
function limitWords(turn: LocalTurn, bot: string, { who, now, timeZone }: Reader): Pick<WaitingWords, "title" | "next"> {
  const limit = capitalized(waitedThing("limit", turn, who));
  if (!turn.resumeAt) return { title: `${limit} is reached.`, next: `${bot} tries again every hour.` };
  if (now === null) return { title: `${limit} is reached.`, next: `${bot} carries on when it resets.` };
  const { resetsAt, when } = resetOf(turn.resumeAt, now, timeZone);
  if (now < resetsAt) return { title: `${limit} resets ${when}.`, next: `${bot} carries on then.` };
  if (now < resetsAt + OVERDUE_MS) return { title: `${limit} has reset.`, next: `${bot} carries on in a moment.` };
  return { title: `${limit} reset ${when}.`, next: `${bot} hasn't started again yet.` };
}

/** To the person whose plan it is, a question; to anyone else, who decides. */
function askWords(turn: LocalTurn, handle: string | undefined, { who, now, timeZone }: Reader): string {
  if (!who.isYou) return `${who.name ?? "The person who asked"} decides if ${handle ? `@${handle}` : "it"} carries on.`;
  if (!turn.resumeAt || now === null) return "Carry on when it resets?";
  const { resetsAt, when } = resetOf(turn.resumeAt, now, timeZone);
  return now < resetsAt ? `Carry on when it resets ${when}?` : "It has reset. Carry on?";
}

function resetOf(resumeAt: string, now: number, timeZone?: string) {
  const resetsAt = Date.parse(resumeAt) - RESET_MARGIN_MS;
  return { resetsAt, when: whenWords(new Date(resetsAt).toISOString(), now, timeZone) };
}

function keptWords(turn: LocalTurn, reason: LocalWaitReason, hasWork: boolean): string {
  const done = turn.plan?.filter((s) => s.done).length ?? 0;
  if (done > 0) return `${done} of ${turn.plan!.length} steps done and kept.`;
  // Only a computer it never reached can be waited for before anything is done.
  return hasWork || reason !== "offline" ? "What it did so far is kept." : "The request is kept.";
}

/** A wait that ended, added to what the reply waited for before. `ms` unknown makes the whole time unknown. */
export function addWait(before: ReplyWait | undefined, turn: LocalTurn, ms: number | undefined): ReplyWait | undefined {
  const reason = notedWait(turn);
  if (!reason) return before;
  const { agent, agentName, desktopName } = turn;
  const isKnown = before?.waits.some((w) => w.reason === reason && w.agent === agent && w.desktopName === desktopName);
  const waits = isKnown ? before!.waits : [...(before?.waits ?? []), { reason, agent, agentName, desktopName }];
  const total = before ? (before.ms === undefined || ms === undefined ? undefined : before.ms + ms) : ms;
  const requesterId = before?.requesterId ?? turn.requesterId;
  return { waits, ...(total === undefined ? {} : { ms: total }), ...(requesterId ? { requesterId } : {}) };
}

/** "Waited 2 h 10 min for your Claude limit and Ali's PC", or undefined for a wait too short to mention. */
export function waitedWords({ waits, ms }: ReplyWait, who: Requester): string | undefined {
  const things = listOf([...new Set(waits.map((w) => waitedThing(w.reason, w, who)))]);
  if (ms === undefined) return `Waited for ${things}`;
  const time = formatWaited(ms);
  return time && `Waited ${time} for ${things}`;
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
/** "a", "a and b", "a, b and c". */
const listOf = (items: string[]) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`);
