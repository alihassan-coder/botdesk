/*
 * The desktop's loop (contract, "Running a turn" and "Safety in the app"): report the agents, take
 * local turns by long poll (at most 2 at once), run each through its agent, stream its events,
 * relay its permission questions until the server decides, and finish it. Network errors back off
 * from 1 s to 30 s with jitter; a 401 means the link is gone.
 */
import { cut, type AgentAdapter, type AgentEnv, type TurnIO, type TurnResult } from "./agents/adapter";
import { checkTurnModel, isSessionId } from "./checks";
import { EventBatch } from "./event-batch";
import { DesktopApiError, MalformedTurnError, type DesktopApi } from "./server-api";
import { guardToolSettings } from "./tool-settings";
import { isAgentId, type ActiveTurn, type AgentId, type DetectedAgent, type LocalTurn, type PermissionAsk, type PermissionDecision, type TurnFinish } from "./types";

export interface RunnerTiming {
  maxTurns: number;
  pollWaitSeconds: number;
  permissionWaitSeconds: number;
  batchMs: number;
  heartbeatMs: number;
  backoffMinMs: number;
  backoffMaxMs: number;
  /** How long stop() waits for turns to finish cleanly. */
  stopGraceMs: number;
  /** Failed calls for one permission question before it's denied. */
  permissionErrorsMax: number;
}

export const RUNNER_TIMING: RunnerTiming = {
  maxTurns: 2,
  pollWaitSeconds: 25,
  permissionWaitSeconds: 25,
  batchMs: 250,
  heartbeatMs: 20_000,
  backoffMinMs: 1_000,
  backoffMaxMs: 30_000,
  stopGraceMs: 8_000,
  permissionErrorsMax: 20,
};

export interface RunnerOptions {
  api: DesktopApi;
  adapters: Map<AgentId, AgentAdapter>;
  env: AgentEnv;
  appVersion: string;
  /** The last detection's results. */
  agents(): DetectedAgent[];
  /** The bot's working folder, created. */
  folderFor(handle: string): Promise<string>;
  /** The connection or the active turns changed. */
  onChange(): void;
  /** The server refused the token (401): forget the link. */
  onUnauthorized(): void;
  timing?: Partial<RunnerTiming>;
  random?: () => number;
}

export type RunnerConnection = "connecting" | "online" | "offline";
/** Why a turn's agent was stopped before it ended by itself. */
type StopReason = "server" | "gone" | "time" | "quit" | "unlinked";

interface Running {
  info: ActiveTurn;
  controller: AbortController;
  reason: StopReason | null;
  done: Promise<void>;
}

const MAX_INPUT_JSON = 20_000;
const FINISH_ATTEMPTS = 5;

export class Runner {
  connection: RunnerConnection = "connecting";
  private readonly timing: RunnerTiming;
  private readonly random: () => number;
  private readonly turns = new Map<string, Running>();
  private readonly loopController = new AbortController();
  private running = false;
  private stopped = false;
  private pendingReport: DetectedAgent[] | null = null;
  private slotWaiters: (() => void)[] = [];
  private loopDone: Promise<void> = Promise.resolve();

  constructor(private readonly options: RunnerOptions) {
    this.timing = { ...RUNNER_TIMING, ...options.timing };
    this.random = options.random ?? Math.random;
  }

  start(): void {
    if (this.running || this.stopped) return;
    this.running = true;
    this.pendingReport = this.options.agents();
    this.loopDone = this.loop();
  }

  activeTurns(): ActiveTurn[] {
    return [...this.turns.values()].map((turn) => turn.info);
  }

  /** Sends the agents report now (and again from the loop if it fails). */
  report(agents: DetectedAgent[]): void {
    this.pendingReport = agents;
    if (this.running) void this.sendReport();
  }

  /**
   * Stops taking turns and stops the agents. "quit" finishes running turns as failed (the app was
   * closed); "unlinked" doesn't call the server again. Waits up to stopGraceMs.
   */
  async stop(reason: "quit" | "unlinked"): Promise<void> {
    this.stopped = true;
    this.running = false;
    this.loopController.abort();
    for (const turn of this.turns.values()) this.stopTurn(turn, reason);
    this.wakeSlotWaiters();
    const all = Promise.all([this.loopDone, ...[...this.turns.values()].map((turn) => turn.done)]);
    await Promise.race([all, sleep(this.timing.stopGraceMs)]);
  }

  /* ---------- The loop ---------- */

  private async loop(): Promise<void> {
    let backoff = this.timing.backoffMinMs;
    while (this.running) {
      try {
        if (this.pendingReport) await this.sendReport(true);
        if (this.turns.size >= this.timing.maxTurns) {
          await this.slotFree();
          continue;
        }
        const asked = Date.now();
        const turn = await this.options.api.nextTurn(this.timing.pollWaitSeconds, this.loopController.signal);
        this.setConnection("online");
        backoff = this.timing.backoffMinMs;
        if (turn && this.running) this.startTurn(turn);
        // A server that answers "nothing" without waiting mustn't be asked in a tight loop.
        else if (!turn && Date.now() - asked < 500) await sleep(1_000, this.loopController.signal);
      } catch (error) {
        if (!this.running) break;
        if (error instanceof DesktopApiError && error.status === 401) return this.unauthorized();
        if (error instanceof MalformedTurnError) {
          void this.finish(error.turnId, { status: "failed", reply: "", error: error.message, sessionId: null, usage: null });
          continue;
        }
        this.setConnection("offline");
        await sleep(this.jitter(backoff), this.loopController.signal);
        backoff = Math.min(backoff * 2, this.timing.backoffMaxMs);
      }
    }
  }

  private async sendReport(fromLoop = false): Promise<void> {
    const agents = this.pendingReport;
    if (!agents) return;
    try {
      await this.options.api.reportAgents({ appVersion: this.options.appVersion, agents });
      if (this.pendingReport === agents) this.pendingReport = null;
      this.setConnection("online");
    } catch (error) {
      if (error instanceof DesktopApiError && error.status === 401) return void this.unauthorized();
      if (fromLoop) throw error; // the loop backs off and tries again
    }
  }

  private setConnection(connection: RunnerConnection): void {
    if (this.connection === connection) return;
    this.connection = connection;
    this.options.onChange();
  }

  private jitter(ms: number): number {
    return Math.round(ms * (0.5 + this.random() * 0.5));
  }

  private slotFree(): Promise<void> {
    return new Promise((resolve) => this.slotWaiters.push(resolve));
  }

  private wakeSlotWaiters(): void {
    const waiters = this.slotWaiters;
    this.slotWaiters = [];
    for (const wake of waiters) wake();
  }

  private unauthorized(): void {
    if (this.stopped) return;
    void this.stop("unlinked");
    this.options.onUnauthorized();
  }

  /* ---------- One turn ---------- */

  private startTurn(turn: LocalTurn): void {
    const controller = new AbortController();
    const running: Running = { info: { id: turn.id, botName: turn.bot.name, agent: turn.agent, startedAt: new Date().toISOString() }, controller, reason: null, done: Promise.resolve() };
    this.turns.set(turn.id, running);
    this.options.onChange();
    running.done = this.runTurn(turn, running).finally(() => {
      this.turns.delete(turn.id);
      this.options.onChange();
      this.wakeSlotWaiters();
    });
  }

  private stopTurn(turn: Running, reason: StopReason): void {
    if (turn.controller.signal.aborted) return;
    turn.reason = reason;
    turn.controller.abort();
  }

  private async runTurn(turn: LocalTurn, running: Running): Promise<void> {
    const { api } = this.options;
    const signal = running.controller.signal;
    const batch = new EventBatch((events) => api.sendEvents(turn.id, events), this.timing, {
      onStop: () => this.stopTurn(running, "server"),
      onGone: () => this.stopTurn(running, "gone"),
      onUnauthorized: () => this.unauthorized(),
    });
    const limit = setTimeout(() => this.stopTurn(running, "time"), Math.max(1, turn.maxSeconds) * 1000);
    let result: TurnResult;
    try {
      const problem = this.check(turn);
      if (problem) {
        result = { status: "failed", reply: "", error: problem };
      } else {
        const adapter = this.options.adapters.get(turn.agent as AgentId) as AgentAdapter;
        const folder = await this.options.folderFor(turn.bot.handle);
        const io: TurnIO = {
          emit: (event) => batch.push(event),
          askPermission: (ask, withdrawn) => this.relayPermission(turn.id, ask, running, batch, withdrawn),
          signal,
        };
        result = await adapter.runTurn({ turn, folder, env: this.options.env }, io);
        if (result.resumeFailed && turn.resumeSessionId && !signal.aborted) {
          // The session to continue is gone: start a fresh one, once.
          result = await adapter.runTurn({ turn: { ...turn, resumeSessionId: null }, folder, env: this.options.env }, io);
        }
      }
    } catch (error) {
      result = { status: "failed", reply: "", error: `The app couldn't run this turn: ${error instanceof Error ? error.message : String(error)}` };
    } finally {
      clearTimeout(limit);
      running.controller.abort(); // the agent is done: anything still waiting on this turn lets go
    }
    await batch.close();
    if (running.reason === "gone" || running.reason === "unlinked") return;
    await this.finish(turn.id, this.toFinish(turn, result, running.reason));
  }

  /** Null when the turn may run here; else why not, in a sentence. */
  private check(turn: LocalTurn): string | null {
    if (!isAgentId(turn.agent) || !this.options.adapters.has(turn.agent)) return `This app doesn't know the local agent "${cut(turn.agent, 40)}".`;
    const agent = this.options.agents().find((a) => a.id === turn.agent);
    if (!agent) return `This computer hasn't checked ${turn.agent} yet.`;
    const problem = checkTurnModel(turn.model, agent);
    if (problem) return problem;
    if (turn.resumeSessionId !== null && !isSessionId(turn.resumeSessionId)) return "The session to continue has an id this app won't pass on.";
    return null;
  }

  private toFinish(turn: LocalTurn, result: TurnResult, reason: StopReason | null): TurnFinish {
    const reply = cut(result.reply ?? "", 200_000);
    const sessionId = result.sessionId && isSessionId(result.sessionId) ? result.sessionId : null;
    const usage = result.usage && Number.isFinite(result.usage.inputTokens) && Number.isFinite(result.usage.outputTokens) ? result.usage : null;
    if (reason === "server") return { status: "cancelled", reply, error: null, sessionId, usage };
    if (reason === "time") return { status: "failed", reply, error: `Stopped after ${duration(turn.maxSeconds)}, the time limit for a turn.`, sessionId, usage };
    if (reason === "quit") return { status: "failed", reply, error: "The BotDesk app was closed on this computer.", sessionId, usage };
    if (result.status === "failed") return { status: "failed", reply, error: cut(result.error || "The local agent failed.", 2_000), sessionId, usage };
    return { status: result.status, reply, error: null, sessionId, usage };
  }

  private async finish(turnId: string, finish: TurnFinish): Promise<void> {
    let wait = this.timing.backoffMinMs;
    for (let attempt = 1; attempt <= FINISH_ATTEMPTS; attempt++) {
      try {
        return await this.options.api.finish(turnId, finish);
      } catch (error) {
        if (error instanceof DesktopApiError && error.status === 401) return this.unauthorized();
        if (error instanceof DesktopApiError && error.status < 500) return; // 404/409: the server is done with it
        if (attempt === FINISH_ATTEMPTS) return;
        await sleep(this.jitter(wait));
        wait = Math.min(wait * 2, this.timing.backoffMaxMs);
      }
    }
  }

  /**
   * Asks the server until it decides: it answers "pending" while a person hasn't, and each call
   * waits up to 25 s. A stopped turn answers deny at once.
   */
  private async relayPermission(turnId: string, ask: PermissionAsk, running: Running, batch: EventBatch, withdrawn?: AbortSignal): Promise<PermissionDecision> {
    // The turn stopping, or the agent no longer waiting for this question, both end the asking.
    const signal = withdrawn ? AbortSignal.any([running.controller.signal, withdrawn]) : running.controller.signal;
    const stopped = (): PermissionDecision =>
      withdrawn?.aborted && !running.controller.signal.aborted ? { decision: "deny", message: "The tool stopped waiting for an answer." } : { decision: "deny", message: "The turn was stopped." };
    await batch.flush(); // the step shows in the chat before its question
    const question = sanitizeAsk(guardToolSettings(ask));
    let backoff = this.timing.backoffMinMs;
    let errors = 0;
    while (!signal.aborted) {
      const asked = Date.now();
      try {
        const answer = await this.options.api.askPermission(turnId, question, this.timing.permissionWaitSeconds, signal);
        if (answer.decision === "allow" || answer.decision === "deny") return { decision: answer.decision, ...(answer.message ? { message: answer.message } : {}) };
        backoff = this.timing.backoffMinMs;
        // A server that answers "pending" without waiting mustn't be asked in a tight loop.
        if (Date.now() - asked < 500) await sleep(1_000, signal);
      } catch (error) {
        if (signal.aborted) break;
        if (error instanceof DesktopApiError && error.status === 401) {
          this.unauthorized();
          break;
        }
        if (error instanceof DesktopApiError && (error.status === 409 || error.status === 404)) {
          this.stopTurn(running, "gone");
          break;
        }
        // The server won't take this question (asking again wouldn't change that): the step doesn't run.
        if (error instanceof DesktopApiError && error.status < 500 && error.status !== 408 && error.status !== 429) {
          return { decision: "deny", message: cut(`BotDesk couldn't ask for approval: ${error.message}`, 500) };
        }
        if (++errors >= this.timing.permissionErrorsMax) return { decision: "deny", message: "BotDesk couldn't reach the server to ask for approval." };
        await sleep(this.jitter(backoff), signal);
        backoff = Math.min(backoff * 2, this.timing.backoffMaxMs);
      }
    }
    // The tool gave up on it while the turn goes on: the approval card ends now, so nobody approves an
    // action that will never run. Best effort: the turn's end expires it anyway.
    if (withdrawn?.aborted && !running.controller.signal.aborted) void this.options.api.withdrawPermission(turnId, question.requestId).catch(() => {});
    return stopped();
  }
}

/** A permission question within the API's limits; a huge input is replaced by its start. */
export function sanitizeAsk(ask: PermissionAsk): PermissionAsk {
  const json = JSON.stringify(ask.input ?? {});
  const input = json.length <= MAX_INPUT_JSON ? ask.input : { truncated: true, preview: json.slice(0, MAX_INPUT_JSON - 200) };
  return {
    requestId: cut(ask.requestId || "permission", 120),
    tool: cut(ask.tool || "tool", 80),
    kind: ask.kind,
    title: cut(ask.title.trim() || "Use a tool", 200),
    summary: cut(ask.summary, 2_000),
    input,
  };
}

/** "1 hour", "5 minutes", "30 seconds". */
function duration(seconds: number): string {
  const plural = (n: number, unit: string) => `${n} ${unit}${n === 1 ? "" : "s"}`;
  if (seconds >= 3600 && seconds % 3600 === 0) return plural(seconds / 3600, "hour");
  if (seconds >= 60) return plural(Math.round(seconds / 60), "minute");
  return plural(seconds, "second");
}

/** Resolves after `ms`, or at once when `signal` aborts. Never rejects. */
function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal?.aborted) return resolve();
    const timer = setTimeout(done, ms);
    signal?.addEventListener("abort", done, { once: true });
    function done() {
      clearTimeout(timer);
      signal?.removeEventListener("abort", done);
      resolve();
    }
  });
}
