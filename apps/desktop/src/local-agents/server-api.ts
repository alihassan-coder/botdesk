/*
 * The desktop routes of the BotDesk API (contract, "API for the desktop app"), typed. `fetch` comes
 * in from outside (Electron's net.fetch in the app, a fake server in tests). Every call has a time
 * limit, and the token goes only in the Authorization header, never in a URL or a log.
 */
import { clampTurnSeconds } from "./checks";
import type { DesktopOut, DetectedAgent, LocalTurn, Link, PermissionAnswer, PermissionAsk, TurnEvent, TurnFinish } from "./types";

export type Fetch = (input: string, init: { method: string; headers: Record<string, string>; body?: string; signal: AbortSignal }) => Promise<{ status: number; text(): Promise<string> }>;

/** The server answered with an error status; `message` is its `detail` when it gave one. */
export class DesktopApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "DesktopApiError";
  }
}

/** The server couldn't be reached, or didn't answer in time. */
export class NetworkError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "NetworkError";
  }
}

/** A turn came back in a shape this app can't run; it's failed by id. */
export class MalformedTurnError extends Error {
  constructor(readonly turnId: string) {
    super("This app couldn't read the turn the server sent.");
    this.name = "MalformedTurnError";
  }
}

export interface DesktopApi {
  getDesktop(): Promise<DesktopOut>;
  reportAgents(body: { appVersion: string; agents: DetectedAgent[] }): Promise<DesktopOut>;
  /** The oldest queued turn, now working; null when none came within `waitSeconds`. */
  nextTurn(waitSeconds: number, signal?: AbortSignal): Promise<LocalTurn | null>;
  sendEvents(turnId: string, events: TurnEvent[]): Promise<{ stop: boolean }>;
  askPermission(turnId: string, ask: PermissionAsk, waitSeconds: number, signal?: AbortSignal): Promise<PermissionAnswer>;
  /** The agent stopped waiting for this question: if nobody answered it, it expires on the server. */
  withdrawPermission(turnId: string, requestId: string): Promise<void>;
  finish(turnId: string, finish: TurnFinish): Promise<void>;
}

const CALL_MS = 20_000;
/** Long polls get their wait plus this. */
const SLACK_MS = 15_000;

export function createDesktopApi({ link, fetch }: { link: Link; fetch: Fetch }): DesktopApi {
  const base = `${link.apiOrigin}/api/v1`;

  async function call(method: string, path: string, { body, signal, timeoutMs = CALL_MS }: { body?: unknown; signal?: AbortSignal; timeoutMs?: number } = {}): Promise<{ status: number; data: unknown }> {
    const limit = AbortSignal.timeout(timeoutMs);
    const combined = signal ? AbortSignal.any([signal, limit]) : limit;
    let response: Awaited<ReturnType<Fetch>>;
    let text: string;
    try {
      response = await fetch(`${base}${path}`, {
        method,
        headers: { authorization: `Bearer ${link.token}`, accept: "application/json", ...(body === undefined ? {} : { "content-type": "application/json" }) },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        signal: combined,
      });
      text = await response.text();
    } catch (error) {
      if (signal?.aborted) throw error;
      throw new NetworkError(limit.aborted ? "The BotDesk server didn't answer in time." : "Couldn't reach the BotDesk server.");
    }
    let data: unknown = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = null;
      }
    }
    if (response.status >= 400) {
      const detail = isRecord(data) && typeof data.detail === "string" ? data.detail : `The server answered ${response.status}.`;
      throw new DesktopApiError(response.status, detail.slice(0, 300));
    }
    return { status: response.status, data };
  }

  const wait = (seconds: number) => Math.max(0, Math.min(25, Math.round(seconds)));

  return {
    async getDesktop() {
      return parseDesktop((await call("GET", "/desktop")).data);
    },
    async reportAgents(body) {
      return parseDesktop((await call("PUT", "/desktop/agents", { body })).data);
    },
    async nextTurn(waitSeconds, signal) {
      const seconds = wait(waitSeconds);
      const { status, data } = await call("GET", `/desktop/turns/next?wait=${seconds}`, { signal, timeoutMs: seconds * 1000 + SLACK_MS });
      if (status === 204 || data === null) return null;
      return parseLocalTurn(data);
    },
    async sendEvents(turnId, events) {
      const { data } = await call("POST", `/desktop/turns/${encodeURIComponent(turnId)}/events`, { body: { events } });
      return { stop: isRecord(data) && data.stop === true };
    },
    async askPermission(turnId, ask, waitSeconds, signal) {
      const seconds = wait(waitSeconds);
      const { data } = await call("POST", `/desktop/turns/${encodeURIComponent(turnId)}/permissions?wait=${seconds}`, { body: ask, signal, timeoutMs: seconds * 1000 + SLACK_MS });
      return parsePermissionAnswer(data);
    },
    async withdrawPermission(turnId, requestId) {
      await call("POST", `/desktop/turns/${encodeURIComponent(turnId)}/permissions/${encodeURIComponent(requestId)}/withdraw`, { body: {} });
    },
    async finish(turnId, finish) {
      await call("POST", `/desktop/turns/${encodeURIComponent(turnId)}/finish`, { body: finish });
    },
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function parseDesktop(data: unknown): DesktopOut {
  if (!isRecord(data) || typeof data.id !== "string") throw new DesktopApiError(502, "The server's answer about this desktop didn't make sense.");
  return { id: data.id, name: typeof data.name === "string" ? data.name : "" };
}

function parsePermissionAnswer(data: unknown): PermissionAnswer {
  const decision = isRecord(data) ? data.decision : undefined;
  if (decision !== "allow" && decision !== "deny" && decision !== "pending") throw new DesktopApiError(502, "The server's answer to a permission question didn't make sense.");
  const record = data as Record<string, unknown>;
  return { decision, approvalId: typeof record.approvalId === "string" ? record.approvalId : null, message: typeof record.message === "string" ? record.message : null };
}

/** A LocalTurnOut, checked field by field. */
export function parseLocalTurn(data: unknown): LocalTurn {
  if (!isRecord(data) || typeof data.id !== "string" || !data.id) throw new DesktopApiError(502, "The server sent a turn with no id.");
  const id = data.id;
  const text = (key: string) => (typeof data[key] === "string" ? (data[key] as string) : null);
  const bot = isRecord(data.bot) ? data.bot : null;
  const turn = {
    id,
    runId: text("runId"),
    orgId: text("orgId"),
    threadId: text("threadId"),
    bot: bot && typeof bot.id === "string" && typeof bot.name === "string" && typeof bot.handle === "string" ? { id: bot.id, name: bot.name, handle: bot.handle } : null,
    agent: text("agent"),
    model: text("model"),
    instructions: text("instructions") ?? "",
    prompt: text("prompt"),
    resumeSessionId: data.resumeSessionId === null || data.resumeSessionId === undefined ? null : text("resumeSessionId"),
    securityLevel: text("securityLevel"),
    maxSeconds: typeof data.maxSeconds === "number" && Number.isFinite(data.maxSeconds) && data.maxSeconds > 0 ? clampTurnSeconds(data.maxSeconds) : null,
    createdAt: text("createdAt") ?? "",
  };
  const required = [turn.runId, turn.orgId, turn.threadId, turn.bot, turn.agent, turn.model, turn.prompt, turn.securityLevel, turn.maxSeconds];
  if (required.some((value) => value === null) || (data.resumeSessionId != null && turn.resumeSessionId === null)) throw new MalformedTurnError(id);
  return turn as LocalTurn;
}
