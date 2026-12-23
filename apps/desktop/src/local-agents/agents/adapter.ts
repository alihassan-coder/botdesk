/*
 * The seam every local agent sits behind (contract, "Desktop app"): find and check the tool
 * (`detect`), and run one local turn with it (`runTurn`). Three adapters fill it: Claude Code,
 * codex app-server, and the Agent Client Protocol for OpenCode, Antigravity and Copilot CLI.
 * Everything that touches the computer comes in through AgentEnv, so tests run fake programs.
 */
import { mkdtemp, rm } from "node:fs/promises";
import { join } from "node:path";
import { JsonRpcPeer, type PeerOptions } from "../process/json-rpc";
import type { TurnTools } from "../bot-tools";
import { delay, runToEnd, type RunningProcess, type RunResult, type SpawnRequest } from "../process/spawn";
import type { AgentId, AgentModel, DetectedAgent, LocalTurn, PermissionAsk, PermissionDecision, PlanLimit, TurnEvent, TurnStatus, Usage } from "../types";

export interface AgentEnv {
  platform: NodeJS.Platform;
  /** The app's environment, passed on to the programs. */
  env: Record<string, string | undefined>;
  /** The system's temp folder; each turn makes its own folder inside and deletes it after. */
  tmpDir: string;
  appVersion: string;
  /** The program's full path, or null when it isn't installed. */
  findExecutable(names: readonly string[], reject?: (path: string) => boolean): Promise<string | null>;
  spawn(request: SpawnRequest): RunningProcess;
}

export interface TurnIO {
  /** Reply text, a step, or a status line; the runner batches them for the server. */
  emit(event: TurnEvent): void;
  /**
   * The server's decision (its policy, or a person). A stopped turn answers deny, and so does a
   * question withdrawn through `withdrawn` (the agent stopped waiting for it).
   */
  askPermission(ask: PermissionAsk, withdrawn?: AbortSignal): Promise<PermissionDecision>;
  /** The bot's own tools, which run on the BotDesk server; null when it has none here. */
  tools: TurnTools | null;
  /** Stopped by the server, unlinked, quitting or out of time. */
  signal: AbortSignal;
}

export interface TurnInput {
  turn: LocalTurn;
  /** The bot's own folder; it exists. */
  folder: string;
  env: AgentEnv;
  /** The agent's version from the last check; null when it isn't known. */
  version: string | null;
}

export interface TurnResult {
  status: TurnStatus;
  reply: string;
  error?: string;
  sessionId?: string;
  usage?: Usage;
  /** It failed because the person's plan is used up until the limit resets. */
  limit?: PlanLimit;
  /** The agent couldn't continue `resumeSessionId` (it's gone): the runner tries once more without it. */
  resumeFailed?: boolean;
}

export interface AgentAdapter {
  readonly id: AgentId;
  readonly name: string;
  /** Never throws, and is time-boxed: a failed check is status "error" with a detail. */
  detect(env: AgentEnv): Promise<DetectedAgent>;
  runTurn(input: TurnInput, io: TurnIO): Promise<TurnResult>;
}

/* ---------- Helpers the adapters share ---------- */

/** Time limits for detection (contract: 10 s for --version, 15 s per sign-in check, 30 s per model probe). */
export interface DetectTimeouts {
  versionMs: number;
  signInMs: number;
  probeMs: number;
  /** How long to listen for more models, for an agent whose providers list theirs after a session starts. */
  modelsMs: number;
}
export const DETECT_TIMEOUTS: DetectTimeouts = { versionMs: 10_000, signInMs: 15_000, probeMs: 30_000, modelsMs: 5_000 };

/** The JSON object in a program's output, even with text around it; null when there's none. */
export function parseJsonObject(text: string): Record<string, unknown> | null {
  const start = text.indexOf("{");
  const end = text.lastIndexOf("}");
  if (start < 0 || end <= start) return null;
  try {
    const value: unknown = JSON.parse(text.slice(start, end + 1));
    return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function asString(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

export const DEFAULT_MODEL: AgentModel = { id: "default", name: "Default" };
export const MAX_MODELS = 100;
const MAX_DETAIL = 200;

export function cut(text: string, max: number): string {
  return text.length <= max ? text : `${text.slice(0, max - 1)}…`;
}

/** The last useful line of a program's error output, short enough for a person to read. */
export function lastLine(text: string, max = 300): string {
  const lines = text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  return cut(lines.at(-1) ?? "", max);
}

export function agentResult(
  base: { id: AgentId; name: string; signInCommand: string | null },
  fields: Partial<Pick<DetectedAgent, "version" | "status" | "detail" | "usesApiKey" | "models">>,
): DetectedAgent {
  const status = fields.status ?? "error";
  const models = status === "ready" ? withDefault(fields.models ?? []) : [];
  return {
    id: base.id,
    name: base.name,
    version: fields.version ?? null,
    status,
    detail: fields.detail ? cut(fields.detail, MAX_DETAIL) : null,
    signInCommand: base.signInCommand,
    usesApiKey: fields.usesApiKey ?? false,
    models,
  };
}

/** `default` first, no duplicates, at most 100. */
function withDefault(models: AgentModel[]): AgentModel[] {
  const seen = new Set<string>(["default"]);
  const unique = models.filter((m) => {
    if (seen.has(m.id)) return false;
    seen.add(m.id);
    return true;
  });
  return [DEFAULT_MODEL, ...unique].slice(0, MAX_MODELS);
}

/** "2.1.347" from "2.1.347 (Claude Code)", "codex-cli 0.159.2" or "v2.0.18". */
export function parseVersion(output: string): string | null {
  const match = output.match(/\d+\.\d+(?:\.\d+)?(?:[-+][0-9A-Za-z.-]+)?/);
  return match ? cut(match[0], 40) : null;
}

/** Whether a version like "2.1.347" is at least `minimum`; false when it isn't known. */
export function isAtLeast(version: string | null, minimum: readonly number[]): boolean {
  const parts = version?.split(/[.+-]/).map(Number) ?? [];
  if (parts.length === 0 || !Number.isInteger(parts[0])) return false;
  for (const [index, least] of minimum.entries()) {
    const part = parts[index] || 0;
    if (part !== least) return part > least;
  }
  return true;
}

/** Unix seconds, as agents give a limit's reset time, as ISO 8601; null when it isn't a time. */
export function isoTime(unixSeconds: unknown): string | null {
  if (typeof unixSeconds !== "number" || !Number.isFinite(unixSeconds) || unixSeconds <= 0 || unixSeconds > 1e11) return null;
  return new Date(unixSeconds * 1000).toISOString();
}

/** Rejects after `ms` with `message`; the promise itself keeps going (callers stop its process). */
export function withTimeout<T>(promise: Promise<T>, ms: number, message: string): Promise<T> {
  let timer: NodeJS.Timeout | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error(message)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/** Runs `program args` to its end with a time limit, through the env's spawn. */
export function runProgram(env: AgentEnv, command: string, args: readonly string[], timeoutMs: number): Promise<RunResult> {
  return runToEnd({ command, args, env: env.env }, { timeoutMs }, (request) => env.spawn(request));
}

/** `<program> --version`, or a sentence saying why it failed. */
export async function readVersion(env: AgentEnv, command: string, timeoutMs: number): Promise<{ version: string } | { error: string }> {
  const result = await runProgram(env, command, ["--version"], timeoutMs);
  if (result.timedOut) return { error: "It didn't answer --version in time." };
  if (result.error) return { error: `It couldn't start: ${cut(result.error, 150)}` };
  const version = parseVersion(result.stdout) ?? parseVersion(result.stderr);
  if (result.code !== 0 || !version) return { error: `--version failed${result.stderr ? `: ${lastLine(result.stderr, 150)}` : "."}` };
  return { version };
}

export interface RpcProgram {
  peer: JsonRpcPeer;
  process: RunningProcess;
  /** The end of what the program wrote to stderr, for error messages. */
  stderrTail(): string;
  /** Closes stdin (ACP agents and codex exit on that), then ends the whole tree if it's still running. */
  close(): Promise<void>;
}

const CLOSE_GRACE_MS = 1_500;

/** Starts a program that speaks newline JSON-RPC on stdin and stdout. */
export function startRpcProgram(env: AgentEnv, request: SpawnRequest, peer: Omit<PeerOptions, "input" | "output">): RpcProgram {
  const running = env.spawn(request);
  let stderr = "";
  running.stderr.setEncoding("utf8").on("data", (chunk: string) => {
    stderr = (stderr + chunk).slice(-4_000);
  });
  const rpc = new JsonRpcPeer({ ...peer, input: running.stdout, output: running.stdin });
  void running.exited.then((exit) => rpc.close(exit.error ? `The program couldn't start: ${exit.error}` : "The program closed its connection."));
  return {
    peer: rpc,
    process: running,
    stderrTail: () => stderr,
    close: async () => {
      rpc.close("Closed by BotDesk.");
      running.stdin.end();
      await Promise.race([running.exited, delay(CLOSE_GRACE_MS)]);
      await running.stop();
    },
  };
}

/** Runs `use` with a new folder under the system temp folder, deleted afterwards whatever happens. */
export async function withTempFolder<T>(tmpDir: string, use: (folder: string) => Promise<T>): Promise<T> {
  const folder = await mkdtemp(join(tmpDir, "botdesk-turn-"));
  try {
    return await use(folder);
  } finally {
    await rm(folder, { recursive: true, force: true, maxRetries: 3, retryDelay: 200 }).catch(() => undefined);
  }
}
