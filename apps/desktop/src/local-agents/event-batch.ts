/*
 * One turn's events on their way to the server: cut to the API's limits, adjacent text merged,
 * sent in batches every 250 ms, and an empty batch every 20 s while nothing happens, so the server
 * knows the desktop is still working. The server's answer can stop the turn.
 */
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

const MAX_TEXT = 20_000;
const MAX_BATCH = 200;
/** While the server can't be reached, events wait here; past this, status lines and then old steps go. */
const MAX_QUEUED = 2_000;

export function cut(text: string, max: number): string {
  return text.length <= max ? text : `${text.slice(0, max - 1)}…`;
}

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
  }
}

export class EventBatch {
  private queue: TurnEvent[] = [];
  private timer: NodeJS.Timeout | null = null;
  private heartbeat: NodeJS.Timeout | null = null;
  private sending: Promise<void> | null = null;
  private closed = false;

  constructor(
    private readonly send: (events: TurnEvent[]) => Promise<{ stop: boolean }>,
    private readonly timing: BatchTiming,
    private readonly callbacks: BatchCallbacks,
  ) {
    this.armHeartbeat();
  }

  push(event: TurnEvent): void {
    if (this.closed) return;
    for (const piece of sanitizeEvent(event)) {
      const last = this.queue.at(-1);
      if (piece.type === "text" && last?.type === "text" && last.text.length + piece.text.length <= MAX_TEXT) last.text += piece.text;
      else this.queue.push(piece);
    }
    this.trim();
    this.timer ??= setTimeout(() => {
      this.timer = null;
      void this.flush();
    }, this.timing.batchMs);
  }

  /** Sends everything queued now (one batch of up to 200 at a time); resolves when it's been tried. */
  async flush(): Promise<void> {
    while (this.sending) await this.sending;
    if (this.timer) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    this.sending = this.sendQueued();
    try {
      await this.sending;
    } finally {
      this.sending = null;
    }
  }

  /** Stops the timers and sends what's left. */
  async close(): Promise<void> {
    if (this.heartbeat) clearTimeout(this.heartbeat);
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    if (this.queue.length > 0) await this.flush();
    this.closed = true;
    this.queue = [];
  }

  private async sendQueued(heartbeat = false): Promise<void> {
    do {
      const batch = this.queue.slice(0, MAX_BATCH);
      if (batch.length === 0 && !heartbeat) return;
      heartbeat = false;
      try {
        const answer = await this.send(batch);
        this.queue = this.queue.slice(batch.length);
        this.armHeartbeat();
        if (answer.stop) this.callbacks.onStop();
      } catch (error) {
        if (error instanceof DesktopApiError && (error.status === 409 || error.status === 404)) {
          this.queue = [];
          return this.callbacks.onGone();
        }
        if (error instanceof DesktopApiError && error.status === 401) {
          this.queue = [];
          return this.callbacks.onUnauthorized();
        }
        // Not reachable now: keep the events, and try again a little later.
        if (!this.closed) this.timer ??= setTimeout(() => {
          this.timer = null;
          void this.flush();
        }, Math.max(this.timing.batchMs * 8, 2_000));
        return;
      }
    } while (this.queue.length > 0);
  }

  private armHeartbeat(): void {
    if (this.closed) return;
    if (this.heartbeat) clearTimeout(this.heartbeat);
    this.heartbeat = setTimeout(() => {
      this.heartbeat = null;
      if (this.closed) return;
      void (async () => {
        while (this.sending) await this.sending;
        this.sending = this.sendQueued(true);
        try {
          await this.sending;
        } finally {
          this.sending = null;
          this.armHeartbeat();
        }
      })();
    }, this.timing.heartbeatMs);
  }

  private trim(): void {
    if (this.queue.length <= MAX_QUEUED) return;
    this.queue = this.queue.filter((event) => event.type !== "status");
    while (this.queue.length > MAX_QUEUED) {
      const index = this.queue.findIndex((event) => event.type === "step");
      if (index < 0) break;
      this.queue.splice(index, 1);
    }
  }
}
