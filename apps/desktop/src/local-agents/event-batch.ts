/*
 * One turn's events on their way to the server: cut to the API's limits, adjacent text merged,
 * sent in batches every 250 ms, and an empty batch every 20 s while nothing happens, so the server
 * knows the desktop is still working. The server's answer can stop the turn. This computer's token never
 * goes along (hidden-token.ts).
 */
import { cut } from "./agents/adapter";
import { isSessionId } from "./checks";
import { HeldWords } from "./hidden-token";
import { DesktopApiError } from "./server-api";
import { STEP_KINDS, type StepKind, type TurnEvent } from "./types";

export interface BatchTiming {
  batchMs: number;
  heartbeatMs: number;
}

export interface BatchCallbacks {
  /** The server said {stop: true}: the run was stopped or the turn cancelled. */
  onStop(): void;
  /** 409 or 404: the turn isn't working any more. */
  onGone(): void;
  /** 401: the link is gone. */
  onUnauthorized(): void;
}

/** Events that came after the first ones, newest first. A server from before one refuses its whole batch (422). */
const NEWER_EVENTS = ["session", "plan"] as const;
type NewerEvent = (typeof NEWER_EVENTS)[number];

const MAX_TEXT = 20_000;
const MAX_BATCH = 200;
const MAX_PLAN_STEPS = 30;
const MAX_PLAN_TEXT = 200;
/** While the server can't be reached, events wait here; past this, status lines and then old steps go. */
const MAX_QUEUED = 2_000;

/** An event within the API's limits, or null when there's nothing to send. Long text becomes several events. */
export function sanitizeEvent(event: TurnEvent): TurnEvent[] {
  switch (event.type) {
    case "text": {
      const pieces: TurnEvent[] = [];
      for (let start = 0; start < event.text.length; start += MAX_TEXT) pieces.push({ type: "text", text: event.text.slice(start, start + MAX_TEXT) });
      return pieces;
    }
    case "status":
      return event.text.trim() ? [{ type: "status", text: cut(event.text.trim(), 200) }] : [];
    case "step": {
      const kind: StepKind = (STEP_KINDS as readonly string[]).includes(event.kind) ? event.kind : "other";
      const step: TurnEvent = { type: "step", id: cut(event.id || "step", 120), title: cut(event.title.trim() || "Tool", 200), kind, status: event.status };
      return [event.detail ? { ...step, detail: cut(event.detail, 2_000) } : step];
    }
    case "plan": {
      const steps = event.steps.map((step) => ({ text: cut(step.text.trim(), MAX_PLAN_TEXT), status: step.status })).filter((step) => step.text);
      return [{ type: "plan", steps: steps.slice(0, MAX_PLAN_STEPS) }];
    }
    case "session":
      return isSessionId(event.id) ? [event] : [];
    case "parked":
      return [event];
  }
}

/** An event for a server that doesn't take these types: a plan becomes a status line with the step it's on, a session is left out. */
function withoutRefused(event: TurnEvent, refused: ReadonlySet<NewerEvent>): TurnEvent[] {
  if (event.type === "session" && refused.has("session")) return [];
  if (event.type !== "plan" || !refused.has("plan")) return [event];
  const current = event.steps.find((step) => step.status === "in_progress") ?? event.steps.find((step) => step.status === "pending");
  return current ? [{ type: "status", text: current.text }] : [];
}

export class EventBatch {
  /** Waiting to be sent. Only these are merged or dropped: what's on its way is never touched. */
  private pending: TurnEvent[] = [];
  private timer: NodeJS.Timeout | null = null;
  private heartbeatTimer: NodeJS.Timeout | null = null;
  /** Sends happen one after another: the last one queued. */
  private tail: Promise<void> = Promise.resolve();
  /** What this server has refused. Each turn finds out by itself: the server may be a newer one by then. */
  private readonly refused = new Set<NewerEvent>();
  /** close() has begun: no new timers. */
  private closing = false;
  private closed = false;
  private readonly words: HeldWords;

  constructor(
    private readonly send: (events: TurnEvent[]) => Promise<{ stop: boolean }>,
    private readonly timing: BatchTiming,
    private readonly callbacks: BatchCallbacks,
    token: string | null = null,
  ) {
    this.words = new HeldWords(token);
    this.armHeartbeat();
  }

  push(event: TurnEvent): void {
    if (event.type === "text") return this.add({ type: "text", text: this.words.next(event.text) });
    this.letGo();
    this.add(event);
  }

  /** Nothing comes right after the last words: what was kept back of them goes too. */
  private letGo(): void {
    this.add({ type: "text", text: this.words.rest() });
  }

  private add(event: TurnEvent): void {
    if (this.closed || (event.type === "text" && !event.text)) return;
    for (const piece of sanitizeEvent(event).flatMap((clean) => withoutRefused(clean, this.refused))) {
      // Each plan is the whole plan: one that hasn't gone out yet is out of date.
      if (piece.type === "plan") this.pending = this.pending.filter((waiting) => waiting.type !== "plan");
      const last = this.pending.at(-1);
      if (piece.type === "text" && last?.type === "text" && last.text.length + piece.text.length <= MAX_TEXT) {
        this.pending[this.pending.length - 1] = { type: "text", text: last.text + piece.text };
      } else {
        this.pending.push(piece);
      }
    }
    this.trim();
    if (!this.closing) this.armBatchTimer(this.timing.batchMs);
  }

  /** Sends everything queued now (up to 200 a batch), after any send on its way. False when the server didn't get all of it. */
  flush(): Promise<boolean> {
    this.letGo();
    this.clearBatchTimer();
    return this.exclusive(() => this.sendPending(false));
  }

  /** Tells the server now that the turn goes on, with whatever is queued. Its answer decides whether the turn still does. */
  heartbeat(): Promise<boolean> {
    this.clearBatchTimer();
    return this.exclusive(() => this.sendPending(true));
  }

  /** Stops the timers and sends what's left. */
  async close(): Promise<void> {
    this.closing = true;
    this.letGo();
    this.clearTimers();
    if (this.pending.length > 0) await this.flush();
    else await this.tail;
    this.clearTimers();
    this.closed = true;
    this.pending = [];
  }

  /* ---------- inside ---------- */

  private exclusive<T>(task: () => Promise<T>): Promise<T> {
    const run = this.tail.then(task);
    this.tail = run.then(
      () => undefined,
      () => undefined,
    );
    return run;
  }

  /** Whether the server has everything. */
  private async sendPending(heartbeat: boolean): Promise<boolean> {
    if (this.closed) return true;
    do {
      if (this.pending.length === 0 && !heartbeat) return true;
      heartbeat = false;
      const batch = this.pending.splice(0, MAX_BATCH);
      try {
        const answer = await this.send(batch);
        this.armHeartbeat();
        if (answer.stop) this.callbacks.onStop();
      } catch (error) {
        if (error instanceof DesktopApiError && (error.status === 409 || error.status === 404)) {
          this.pending = [];
          this.callbacks.onGone();
          return false;
        }
        if (error instanceof DesktopApiError && error.status === 401) {
          this.pending = [];
          this.callbacks.onUnauthorized();
          return false;
        }
        const newest = error instanceof DesktopApiError && error.status === 422 ? NEWER_EVENTS.find((type) => batch.some((event) => event.type === type)) : undefined;
        if (newest) {
          this.refused.add(newest);
          this.pending = [...batch, ...this.pending].flatMap((event) => withoutRefused(event, this.refused));
          continue;
        }
        // Not reachable now: put the events back in front, and try again a little later.
        this.pending = [...batch, ...this.pending];
        this.trim();
        if (!this.closing) this.armBatchTimer(Math.max(this.timing.batchMs * 8, 2_000));
        return false;
      }
    } while (this.pending.length > 0);
    return true;
  }

  private armBatchTimer(ms: number): void {
    this.timer ??= setTimeout(() => {
      this.timer = null;
      void this.exclusive(() => this.sendPending(false));
    }, ms);
  }

  private clearBatchTimer(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }

  private armHeartbeat(): void {
    if (this.closing) return;
    if (this.heartbeatTimer) clearTimeout(this.heartbeatTimer);
    this.heartbeatTimer = setTimeout(() => {
      this.heartbeatTimer = null;
      if (this.closing) return;
      void this.exclusive(() => this.sendPending(true)).finally(() => this.armHeartbeat());
    }, this.timing.heartbeatMs);
  }

  private clearTimers(): void {
    this.clearBatchTimer();
    if (this.heartbeatTimer) clearTimeout(this.heartbeatTimer);
    this.heartbeatTimer = null;
  }

  /**
   * Past MAX_QUEUED waiting events: status lines go first, then the oldest steps. The last step of each kind
   * stays: the server judges the agent's questions by what it has read (ADR 0042).
   */
  private trim(): void {
    if (this.pending.length <= MAX_QUEUED) return;
    this.pending = this.pending.filter((event) => event.type !== "status");
    while (this.pending.length > MAX_QUEUED) {
      const index = this.pending.findIndex((event, at) => event.type === "step" && this.pending.some((later, i) => i > at && later.type === "step" && later.kind === event.kind));
      if (index < 0) break;
      this.pending.splice(index, 1);
    }
  }
}
