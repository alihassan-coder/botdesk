/*
 * The desktop routes of the BotDesk API (contract, "API for the desktop app"), typed. `fetch` comes
 * in from outside (Electron's net.fetch in the app, a fake server in tests). Every call has a time
 * limit, and the token goes only in the Authorization header, never in a URL, a log or what's sent.
 */
import { clampTurnSeconds } from "./checks";
import { FETCH_FILE, SEND_FILE } from "./file-tools";
import { withoutToken } from "./hidden-token";
import type { BotTool, BotToolAnswer, BotToolCall, BotTools, DesktopOut, DetectedAgent, LocalTurn, Link, PermissionAnswer, PermissionAsk, TurnEvent, TurnFinish, WaitingFor } from "./types";

export type Fetch = (input: string, init: { method: string; headers: Record<string, string>; body?: string | Uint8Array<ArrayBuffer>; signal: AbortSignal }) => Promise<{ status: number; headers: { get(name: string): string | null }; text(): Promise<string>; arrayBuffer(): Promise<ArrayBuffer> }>;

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

/** The server couldn't be reached, or didn't answer in time: try again later. */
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
  /**
   * The oldest turn for this computer, now working; null when none came within `waitSeconds`. `running` are the
   * turns this app still runs an agent for: one that isn't among them and that it had is handed out again.
   */
  nextTurn(waitSeconds: number, running: string[], signal?: AbortSignal): Promise<LocalTurn | null>;
  sendEvents(turnId: string, events: TurnEvent[]): Promise<{ stop: boolean }>;
  askPermission(turnId: string, ask: PermissionAsk, waitSeconds: number, signal?: AbortSignal): Promise<PermissionAnswer>;
  /** The agent stopped waiting for this question: if nobody answered it, it expires on the server. `why`: what the card says. */
  withdrawPermission(turnId: string, requestId: string, why?: "person-acted"): Promise<void>;
  /** The bot's tools for this turn. A server from before them answers 404. */
  listTools(turnId: string, signal?: AbortSignal): Promise<BotTools>;
  /** Makes a call, or asks how it's going: repeats with the same `callId` are the same call. */
  callTool(turnId: string, call: BotToolCall, waitSeconds: number, signal?: AbortSignal): Promise<BotToolAnswer>;
  /** A file from this computer, as a call (ADR 0057): repeats with the same `callId` are the same call. */
  sendFile(turnId: string, file: { callId: string; path: string; data: Buffer }, signal?: AbortSignal): Promise<BotToolAnswer>;
  /** A file of BotDesk's, or the answer of a call that failed (there's no such file). */
  fetchFile(turnId: string, file: { path: string; shared: boolean }, signal?: AbortSignal): Promise<Uint8Array | BotToolAnswer>;
  /** The agent stopped waiting for this call: an approval nobody answered expires on the server. */
  withdrawTool(turnId: string, callId: string): Promise<void>;
  finish(turnId: string, finish: TurnFinish): Promise<void>;
}

const CALL_MS = 20_000;
/** Listing tools can mean asking the bot's MCP servers. */
const LIST_TOOLS_MS = 60_000;
/** A tool that needs no approval runs inside the request; the slowest (the bot's computer) may take 11 minutes. */
const TOOL_CALL_MS = 700_000;
/** Some megabytes, over a slow line. */
const FILE_MS = 300_000;
/** Long polls get their wait plus this. */
const SLACK_MS = 15_000;

const BYTES = "application/octet-stream";

/** `bytes`: a file, sent instead of a JSON body, or answered instead of one. */
export type Call = (method: string, path: string, options?: { body?: unknown; bytes?: Buffer; signal?: AbortSignal; timeoutMs?: number }) => Promise<{ status: number; data: unknown; bytes?: Uint8Array }>;

/** Calls the API of the server at `origin`, with `token` when there is one. Throws DesktopApiError and NetworkError. */
export function createCaller({ origin, token, fetch }: { origin: string; token: string | null; fetch: Fetch }): Call {
  const base = `${origin}/api/v1`;

  return async (method, path, { body, bytes, signal, timeoutMs = CALL_MS } = {}) => {
    const limit = AbortSignal.timeout(timeoutMs);
    const combined = signal ? AbortSignal.any([signal, limit]) : limit;
    let response: Awaited<ReturnType<Fetch>>;
    let text: string;
    const content = bytes ? { type: BYTES, body: new Uint8Array(bytes) } : body === undefined ? null : { type: "application/json", body: withoutToken(JSON.stringify(body), token) };
    try {
      response = await fetch(`${base}${path}`, {
        method,
        headers: { ...(token === null ? {} : { authorization: `Bearer ${token}` }), accept: "application/json", ...(content ? { "content-type": content.type } : {}) },
        ...(content ? { body: content.body } : {}),
        signal: combined,
      });
      if (response.status < 400 && response.headers.get("content-type")?.startsWith(BYTES)) return { status: response.status, data: null, bytes: new Uint8Array(await response.arrayBuffer()) };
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
      const detail = isRecord(data) && typeof data.detail === "string" ? data.detail : null;
      // BotDesk says why, and then the link is gone. A proxy's or a network's own sign-in page passes.
      if (response.status === 401 && detail === null) throw new NetworkError("Something in front of the BotDesk server asked for a sign-in.");
      throw new DesktopApiError(response.status, (detail ?? `The server answered ${response.status}.`).slice(0, 300));
    }
    return { status: response.status, data };
  };
}

export function createDesktopApi({ link, fetch }: { link: Link; fetch: Fetch }): DesktopApi {
  const call = createCaller({ origin: link.apiOrigin, token: link.token, fetch });
  const wait = (seconds: number) => Math.max(0, Math.min(25, Math.round(seconds)));

  return {
    async getDesktop() {
      return parseDesktop((await call("GET", "/desktop")).data);
    },
    async reportAgents(body) {
      return parseDesktop((await call("PUT", "/desktop/agents", { body })).data);
    },
    async nextTurn(waitSeconds, running, signal) {
      const seconds = wait(waitSeconds);
      const { status, data } = await call("GET", `/desktop/turns/next?wait=${seconds}&running=${running.map(encodeURIComponent).join(",")}`, { signal, timeoutMs: seconds * 1000 + SLACK_MS });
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
    async withdrawPermission(turnId, requestId, why) {
      await call("POST", `/desktop/turns/${encodeURIComponent(turnId)}/permissions/${encodeURIComponent(requestId)}/withdraw`, { body: why ? { why } : {} });
    },
    async listTools(turnId, signal) {
      return parseTools((await call("GET", `/desktop/turns/${encodeURIComponent(turnId)}/tools`, { signal, timeoutMs: LIST_TOOLS_MS })).data);
    },
    async callTool(turnId, toolCall, waitSeconds, signal) {
      const { data } = await call("POST", `/desktop/turns/${encodeURIComponent(turnId)}/tool-calls?wait=${wait(waitSeconds)}`, { body: toolCall, signal, timeoutMs: TOOL_CALL_MS });
      return parseToolAnswer(data);
    },
    async sendFile(turnId, { callId, path, data: bytes }, signal) {
      const query = `callId=${encodeURIComponent(callId)}&path=${encodeURIComponent(path)}`;
      try {
        return parseToolAnswer((await call("POST", `/desktop/turns/${encodeURIComponent(turnId)}/files?${query}`, { bytes, signal, timeoutMs: FILE_MS })).data);
      } catch (error) {
        // Something in front of the server may take less than the server does, and doesn't say so in words.
        if (error instanceof DesktopApiError && error.status === 413) throw new DesktopApiError(413, "That file is too big for this BotDesk server.");
        throw error;
      }
    },
    async fetchFile(turnId, file, signal) {
      const { data, bytes } = await call("POST", `/desktop/turns/${encodeURIComponent(turnId)}/files/fetch`, { body: file, signal, timeoutMs: FILE_MS });
      return bytes ?? parseToolAnswer(data);
    },
    async withdrawTool(turnId, callId) {
      await call("POST", `/desktop/turns/${encodeURIComponent(turnId)}/tool-calls/${encodeURIComponent(callId)}/withdraw`, { body: {} });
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
  return { decision, approvalId: typeof record.approvalId === "string" ? record.approvalId : null, message: typeof record.message === "string" ? record.message : null, park: record.park === true, mayLeaveSite: record.mayLeaveSite === true };
}

const TOOL_NAME = /^[A-Za-z0-9_-]{1,64}$/;

/** The turn's tools; one that isn't shaped like a tool is left out rather than losing the rest. */
function parseTools(data: unknown): BotTools {
  if (!isRecord(data) || !Array.isArray(data.tools)) throw new DesktopApiError(502, "The server's list of tools didn't make sense.");
  const files = isRecord(data.fileTools) && Array.isArray(data.fileTools.tools) ? data.fileTools : null;
  return {
    tools: toolsIn(data.tools),
    instructions: typeof data.instructions === "string" ? data.instructions : "",
    files: files && {
      tools: toolsIn(files.tools as unknown[]).filter((tool) => tool.name === SEND_FILE || tool.name === FETCH_FILE),
      instructions: typeof files.instructions === "string" ? files.instructions : "",
      maxBytes: typeof files.maxBytes === "number" && files.maxBytes > 0 ? files.maxBytes : 0,
    },
    browser: data.browserHolds === true,
  };
}

function toolsIn(list: unknown[]): BotTool[] {
  return list.flatMap((tool): BotTool[] => {
    if (!isRecord(tool) || typeof tool.name !== "string" || !TOOL_NAME.test(tool.name)) return [];
    return [
      {
        name: tool.name,
        title: typeof tool.title === "string" ? tool.title : "",
        description: typeof tool.description === "string" ? tool.description : "",
        inputSchema: isRecord(tool.inputSchema) ? { ...tool.inputSchema, type: "object" } : { type: "object" },
        readOnly: tool.readOnly === true,
      },
    ];
  });
}

const WAITING_FOR: readonly WaitingFor[] = ["approval", "teammate", "running"];

function parseToolAnswer(data: unknown): BotToolAnswer {
  if (isRecord(data) && data.status === "done") return { status: "done", text: typeof data.text === "string" ? data.text : "", isError: data.isError === true };
  if (isRecord(data) && data.status === "pending") return { status: "pending", waitingFor: WAITING_FOR.find((what) => what === data.waitingFor) ?? "running", park: data.park === true };
  throw new DesktopApiError(502, "The server's answer to a tool call didn't make sense.");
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
    continues: data.continues === true,
    securityLevel: text("securityLevel"),
    maxSeconds: typeof data.maxSeconds === "number" && Number.isFinite(data.maxSeconds) && data.maxSeconds > 0 ? clampTurnSeconds(data.maxSeconds) : null,
    createdAt: text("createdAt") ?? "",
  };
  const required = [turn.runId, turn.orgId, turn.threadId, turn.bot, turn.agent, turn.model, turn.prompt, turn.securityLevel, turn.maxSeconds];
  if (required.some((value) => value === null) || (data.resumeSessionId != null && turn.resumeSessionId === null)) throw new MalformedTurnError(id);
  return turn as LocalTurn;
}
