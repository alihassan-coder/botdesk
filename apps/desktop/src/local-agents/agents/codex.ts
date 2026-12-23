/*
 * Codex, driven through `codex app-server` (ADR 0033 §6): JSONL with no "jsonrpc" field. Method
 * and field names are those of codex-cli 0.159.2 to 0.180.0, read from `codex app-server generate-ts`:
 * thread/start | thread/resume → turn/start → item/* notifications → turn/completed, and the
 * approval requests item/commandExecution/requestApproval and item/fileChange/requestApproval.
 * The bot's own tools are an MCP server in the thread's config: for this thread only, so the person's
 * ~/.codex/config.toml stays as it is, and over stdin, so its secret address is on no command line.
 */
import { TOOLS_SERVER, toolsEndpoint, withToolInstructions } from "../bot-tools";
import { WAIT_MS } from "../checks";
import { startMcpServer } from "../mcp-server";
import { RpcError, type JsonRpcPeer } from "../process/json-rpc";
import type { AgentModel, PlanLimit, PlanStep, StepKind, StepStatus, TurnEvent, Usage } from "../types";
import {
  agentResult,
  asString,
  cut,
  DETECT_TIMEOUTS,
  errorMessage,
  isAtLeast,
  isoTime,
  isRecord,
  lastLine,
  readVersion,
  runProgram,
  startRpcProgram,
  withTimeout,
  type AgentAdapter,
  type AgentEnv,
  type DetectTimeouts,
  type RpcProgram,
  type TurnInput,
  type TurnIO,
  type TurnResult,
} from "./adapter";

const BASE = { id: "codex", name: "Codex", signInCommand: "codex login" } as const;
const PROGRAMS = ["codex"];
const REQUEST_MS = 30_000;
const STOP_WAIT_MS = 5_000;
const MAX_MODEL_PAGES = 5;
/** What Codex offers its model that doesn't fit a bot's turn. */
const OFF = {
  // A goal has Codex begin turns by itself: right after this one, where it's cut off, and before a person's next message.
  "features.goals": false,
  // A program that's open for typing (a shell, Python) is asked about once, and then runs all that's typed into it.
  "features.unified_exec_tty": false,
};
/** From here on, Codex knows that last name. Before, all its open programs go: each command is one of its own again. */
const TTY_SWITCH_SINCE = [0, 154];
/** From here on, tools can be kept out of the model's JavaScript. Before, Codex refuses a thread that asks for it. */
const DIRECT_TOOLS_SINCE = [0, 142];

export function createCodexAdapter({ timeouts = DETECT_TIMEOUTS }: { timeouts?: DetectTimeouts } = {}): AgentAdapter {
  return {
    id: BASE.id,
    name: BASE.name,
    detect: (env) => detect(env, timeouts).catch((error) => agentResult(BASE, { status: "error", detail: `The check failed: ${errorMessage(error)}` })),
    runTurn,
  };
}

async function initialize(peer: JsonRpcPeer, appVersion: string, signal?: AbortSignal): Promise<void> {
  await peer.request("initialize", { clientInfo: { name: "botdesk", title: "BotDesk", version: appVersion || "0.0.0" }, capabilities: null }, { timeoutMs: REQUEST_MS, signal });
  peer.notify("initialized", undefined);
}

async function detect(env: AgentEnv, timeouts: DetectTimeouts) {
  const exe = await env.findExecutable(PROGRAMS);
  if (!exe) return agentResult(BASE, { status: "not_installed" });
  const version = await readVersion(env, exe, timeouts.versionMs);
  if ("error" in version) return agentResult(BASE, { status: "error", detail: version.error });
  const found = { version: version.version };

  const login = await runProgram(env, exe, ["login", "status"], timeouts.signInMs);
  if (login.timedOut) return agentResult(BASE, { ...found, status: "error", detail: "`codex login status` didn't answer in time." });
  if (login.code !== 0) return agentResult(BASE, { ...found, status: "signed_out", detail: "Not signed in. Run `codex login` in a terminal." });

  const program = startRpcProgram(env, { command: exe, args: ["app-server"], env: env.env, cwd: env.tmpDir }, { jsonrpcField: false });
  try {
    const { account, models } = await withTimeout(probe(program.peer, env.appVersion), timeouts.probeMs, "Codex didn't list its models in time.");
    const envKey = Boolean(env.env.OPENAI_API_KEY);
    const usesApiKey = envKey || account.type === "apiKey";
    const detail =
      account.type === "chatgpt"
        ? `Signed in with ChatGPT${account.planType ? ` (${capitalize(account.planType)})` : ""}${envKey ? "; OPENAI_API_KEY is also set for this app" : ""}`
        : account.type === "apiKey"
          ? "Using an API key"
          : "Signed in";
    return agentResult(BASE, { ...found, status: "ready", detail, usesApiKey, models });
  } catch (error) {
    return agentResult(BASE, { ...found, status: "error", detail: `Couldn't ask Codex for its models: ${errorMessage(error)}` });
  } finally {
    await program.close();
  }
}

async function probe(peer: JsonRpcPeer, appVersion: string): Promise<{ account: { type?: string; planType?: string }; models: AgentModel[] }> {
  await initialize(peer, appVersion);
  const read = await peer.request<unknown>("account/read", {}, { timeoutMs: REQUEST_MS });
  const account = isRecord(read) && isRecord(read.account) ? { type: asString(read.account.type), planType: asString(read.account.planType) } : {};
  const models: AgentModel[] = [];
  let cursor: string | null = null;
  for (let page = 0; page < MAX_MODEL_PAGES; page++) {
    const list: unknown = await peer.request("model/list", { limit: 100, includeHidden: false, ...(cursor ? { cursor } : {}) }, { timeoutMs: REQUEST_MS });
    if (!isRecord(list) || !Array.isArray(list.data)) break;
    for (const model of list.data) {
      if (!isRecord(model) || model.hidden === true) continue;
      const id = asString(model.id);
      if (id) models.push({ id, name: asString(model.displayName) || id });
    }
    cursor = asString(list.nextCursor) ?? null;
    if (!cursor) break;
  }
  return { account, models };
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/* ---------- A turn ---------- */

async function runTurn({ turn, folder, env, version }: TurnInput, io: TurnIO): Promise<TurnResult> {
  const exe = await env.findExecutable(PROGRAMS);
  if (!exe) return { status: "failed", reply: "", error: "Codex isn't installed on this computer any more." };
  const state = new CodexTurn(io);
  const mcp = io.tools ? await startMcpServer({ [TOOLS_SERVER]: toolsEndpoint(io.tools) }) : null;
  const program = startRpcProgram(env, { command: exe, args: ["app-server"], env: env.env, cwd: folder }, {
    jsonrpcField: false,
    onNotification: (method, params) => state.notification(method, params),
    onRequest: (method, params, id) => state.request(method, params, id),
  });
  try {
    return await drive(program, state, { turn, folder, env, version, toolsUrl: mcp?.urls[TOOLS_SERVER] ?? null }, io);
  } catch (error) {
    if (io.signal.aborted) return { status: "cancelled", reply: state.reply(), ...state.session() };
    const why = lastLine(program.stderrTail()) || errorMessage(error);
    return { status: "failed", reply: state.reply(), error: cut(`Codex: ${why}`, 2000), ...state.session() };
  } finally {
    await program.close();
    await mcp?.close();
  }
}

/**
 * Codex's own web search. Set to "live" it opens pages without asking, and an address can carry out what it read on
 * this computer (ADR 0042). So a bot's turn gets Codex's default: OpenAI's saved copy of the web. For a page as it is
 * now, the bot has BotDesk's own tools, which ask. Off in the person's own Codex, it stays off.
 */
async function webSearch(peer: JsonRpcPeer, folder: string, signal: AbortSignal): Promise<"cached" | "disabled"> {
  try {
    const answer = await peer.request("config/read", { cwd: folder }, { timeoutMs: REQUEST_MS, signal });
    return isRecord(answer) && isRecord(answer.config) && answer.config.web_search === "disabled" ? "disabled" : "cached";
  } catch (error) {
    if (error instanceof RpcError) return "cached"; // an older Codex doesn't know the question
    throw error;
  }
}

interface DriveInput extends TurnInput {
  /** The bot's tools' local server; null without tools. */
  toolsUrl: string | null;
}

async function drive(program: RpcProgram, state: CodexTurn, { turn, folder, env, version, toolsUrl }: DriveInput, io: TurnIO): Promise<TurnResult> {
  const { peer } = program;
  const signal = io.signal;
  await initialize(peer, env.appVersion, signal);
  const web = await webSearch(peer, folder, signal);
  const instructions = withToolInstructions(turn.instructions, io.tools);
  const settings = {
    cwd: folder,
    approvalPolicy: "untrusted",
    // Questions come to BotDesk, whatever the person's own Codex config says: `auto_review` or
    // `guardian_subagent` there would have Codex approve its own actions and BotDesk never see them.
    approvalsReviewer: "user",
    sandbox: turn.securityLevel === "read-only" ? "read-only" : "workspace-write",
    ...(turn.model !== "default" ? { model: turn.model } : {}),
    ...(instructions ? { developerInstructions: instructions } : {}),
    config: {
      ...OFF,
      ...(isAtLeast(version, TTY_SWITCH_SINCE) ? {} : { "features.unified_exec": false }),
      web_search: web,
      ...(toolsUrl
        ? {
            [`mcp_servers.${TOOLS_SERVER}`]: {
              url: toolsUrl,
              // BotDesk's server decides these calls: no second question from Codex.
              default_tools_approval_mode: "approve",
              tool_timeout_sec: WAIT_MS / 1000,
            },
            // Called from the model's JavaScript ("code mode"), a tool that waits for a person is left behind after
            // 30 seconds, and the model pays to look again or ends its turn. Called directly, it's waited for.
            ...(isAtLeast(version, DIRECT_TOOLS_SINCE) ? { "features.code_mode.direct_only_tool_namespaces": [`mcp__${TOOLS_SERVER}`] } : {}),
          }
        : {}),
    },
  };
  let thread: unknown;
  if (turn.resumeSessionId) {
    try {
      thread = await peer.request("thread/resume", { threadId: turn.resumeSessionId, excludeTurns: true, ...settings }, { timeoutMs: REQUEST_MS, signal });
    } catch (error) {
      if (error instanceof RpcError) return { status: "failed", reply: "", error: cut(`Codex couldn't continue the session: ${error.message}`, 2000), resumeFailed: true };
      throw error;
    }
  } else {
    thread = await peer.request("thread/start", settings, { timeoutMs: REQUEST_MS, signal });
  }
  const threadId = isRecord(thread) && isRecord(thread.thread) ? asString(thread.thread.id) : undefined;
  if (!threadId) throw new Error("It didn't start a thread.");
  state.threadId = threadId;
  io.emit({ type: "session", id: threadId });

  // A continued thread keeps the instructions it began with (until Codex compacts it), so the ones of now,
  // with today's date and what the bot remembers, come with the prompt.
  const text = turn.resumeSessionId && instructions ? `Your instructions from BotDesk, as they are now:\n\n${instructions}\n\n---\n\n${turn.prompt}` : turn.prompt;
  const started = await peer.request("turn/start", { threadId, input: [{ type: "text", text, text_elements: [] }] }, { timeoutMs: REQUEST_MS, signal });
  const turnId = isRecord(started) && isRecord(started.turn) ? asString(started.turn.id) : undefined;
  if (!turnId) throw new Error("It didn't start the turn.");
  state.turnId = turnId;

  const closed = program.process.exited.then(() => null);
  const stopped = new Promise<"stopped">((resolve) => {
    if (signal.aborted) resolve("stopped");
    signal.addEventListener("abort", () => resolve("stopped"), { once: true });
  });
  const outcome = await Promise.race([state.completed(turnId), closed, stopped]);

  if (outcome === "stopped") {
    peer.request("turn/interrupt", { threadId, turnId }, { timeoutMs: STOP_WAIT_MS }).catch(() => undefined);
    await Promise.race([state.completed(turnId), closed, new Promise((resolve) => setTimeout(resolve, STOP_WAIT_MS))]);
    return { status: "cancelled", reply: state.reply(), ...state.session() };
  }
  if (outcome === null) throw new Error(lastLine(program.stderrTail()) || "It stopped before the turn ended.");
  if (outcome.status === "completed") return { status: "succeeded", reply: state.reply(), ...state.session(), ...(state.usage() ? { usage: state.usage() } : {}) };
  const why = outcome.error ?? state.error ?? (outcome.status === "interrupted" ? "The turn was interrupted." : "The turn failed.");
  const limit = outcome.limitReached || state.limitReached ? await readLimit(peer) : null;
  return { status: "failed", reply: state.reply(), error: cut(`Codex: ${why}`, 2000), ...state.session(), ...(limit ? { limit } : {}) };
}

/** The plan's limit that was reached: the full window of the usage, the one that resets last when both are full. */
async function readLimit(peer: JsonRpcPeer): Promise<PlanLimit> {
  const unknown: PlanLimit = { resetsAt: null, name: "plan" };
  let answer: unknown;
  try {
    answer = await peer.request("account/rateLimits/read", undefined, { timeoutMs: REQUEST_MS });
  } catch {
    return unknown;
  }
  if (!isRecord(answer)) return unknown;
  const full = (usage: unknown) => (isRecord(usage) ? [usage.primary, usage.secondary].filter(isRecord).filter((window) => num(window.usedPercent) >= 100) : []);
  // The account's own usage first; a model can also have a limit of its own.
  const windows = [answer.rateLimits, ...(isRecord(answer.rateLimitsByLimitId) ? Object.values(answer.rateLimitsByLimitId) : [])].map(full).find((found) => found.length > 0);
  const last = windows?.reduce((latest, window) => (num(window.resetsAt) > num(latest.resetsAt) ? window : latest));
  if (!last) return unknown;
  const minutes = num(last.windowDurationMins);
  return { resetsAt: isoTime(last.resetsAt), name: minutes === 0 ? "plan" : minutes <= 24 * 60 ? "session" : "weekly" };
}

/** Whether a turn's error says the plan is used up. */
function isUsageLimit(error: unknown): boolean {
  return isRecord(error) && error.codexErrorInfo === "usageLimitExceeded";
}

interface Tokens {
  input: number;
  output: number;
}

interface Completion {
  status: string;
  error: string | null;
  limitReached: boolean;
}

/** What codex app-server said during one turn, turned into BotDesk's events, and its approval requests relayed. */
class CodexTurn {
  threadId: string | undefined;
  turnId: string | undefined;
  error: string | undefined;
  limitReached = false;
  private collected = "";
  private lastMessage = "";
  /** What it told or asked the person while it went on working: part of its answer, whatever it says last. */
  private readonly toldOnTheWay: string[] = [];
  private lastItemId: string | undefined;
  private readonly deltas = new Set<string>();
  private readonly files = new Map<string, string[]>();
  private readonly done = new Map<string, Completion>();
  private readonly waiters = new Map<string, (completion: Completion) => void>();
  /** Questions waiting for BotDesk, by Codex's request id, so `serverRequest/resolved` can withdraw one. */
  private readonly asking = new Map<string, AbortController>();
  /** By turn, since a thread's numbers go on from its earlier turns: where the turn began, and where it is. */
  private readonly tokens = new Map<string, { base: Tokens; latest: Tokens; helper: boolean }>();

  constructor(private readonly io: TurnIO) {}

  session(): { sessionId?: string } {
    return this.threadId ? { sessionId: this.threadId } : {};
  }

  reply(): string {
    return [...this.toldOnTheWay, this.lastMessage].filter(Boolean).join("\n\n") || this.collected;
  }

  usage(): Usage | undefined {
    // Only this turn and its helpers': when a thread continues, Codex first says again what its last turn used.
    const turns = [...this.tokens].filter(([turnId, { helper }]) => helper || turnId === this.turnId).map(([, tokens]) => tokens);
    if (turns.length === 0) return undefined;
    const sum = (of: keyof Tokens) => turns.reduce((all, { base, latest }) => all + Math.max(0, latest[of] - base[of]), 0);
    return { inputTokens: sum("input"), outputTokens: sum("output") };
  }

  completed(turnId: string): Promise<Completion> {
    const done = this.done.get(turnId);
    if (done) return Promise.resolve(done);
    return new Promise((resolve) => this.waiters.set(turnId, resolve));
  }

  notification(method: string, params: unknown): void {
    if (!isRecord(params)) return;
    // Its helpers (sub-agents) work on threads of their own, reported here as well. What they do belongs to this
    // turn; what they say and plan is for the agent that asked them, not for the chat.
    const helper = this.threadId !== undefined && typeof params.threadId === "string" && params.threadId !== this.threadId;
    if (helper && (method === "item/agentMessage/delta" || method === "turn/plan/updated" || method === "error")) return;
    if (helper && isRecord(params.item) && params.item.type === "agentMessage") return;
    switch (method) {
      // Codex settled one of its questions itself (it timed out, or the turn moved on): it's withdrawn.
      case "serverRequest/resolved":
        return void this.asking.get(String(params.requestId))?.abort();
      case "item/agentMessage/delta":
        return this.delta(asString(params.itemId), asString(params.delta));
      case "item/started":
        return this.item(params.item, "started");
      case "item/completed":
        return this.item(params.item, "completed");
      case "turn/plan/updated":
        return this.plan(params.plan);
      case "thread/tokenUsage/updated":
        return this.tokenUsage(params, helper);
      case "error":
        if (params.willRetry !== true && isRecord(params.error)) {
          this.error = asString(params.error.message) ?? this.error;
          this.limitReached = isUsageLimit(params.error);
        }
        return;
      case "turn/completed": {
        if (!isRecord(params.turn)) return;
        const id = asString(params.turn.id);
        if (!id) return;
        const completion: Completion = { status: asString(params.turn.status) ?? "failed", error: isRecord(params.turn.error) ? (asString(params.turn.error.message) ?? null) : null, limitReached: isUsageLimit(params.turn.error) };
        this.done.set(id, completion);
        this.waiters.get(id)?.(completion);
        return;
      }
    }
  }

  private emit(event: TurnEvent): void {
    this.io.emit(event);
  }

  private text(itemId: string | undefined, text: string): void {
    if (!text) return;
    const gap = itemId !== this.lastItemId && this.collected && !/\s$/.test(this.collected) ? "\n\n" : "";
    this.lastItemId = itemId;
    this.collected += gap + text;
    this.emit({ type: "text", text: gap + text });
  }

  private delta(itemId: string | undefined, delta: string | undefined): void {
    if (!delta) return;
    if (itemId) this.deltas.add(itemId);
    this.text(itemId, delta);
  }

  private item(item: unknown, phase: "started" | "completed"): void {
    if (!isRecord(item)) return;
    const id = asString(item.id);
    if (!id) return;
    if (item.type === "agentMessage") {
      if (phase !== "completed") return;
      const text = asString(item.text) ?? "";
      if (!this.deltas.has(id)) this.text(id, text);
      if (item.delivery === "async") this.toldOnTheWay.push(text);
      else if (text) this.lastMessage = text;
      return;
    }
    // BotDesk's server records its own tools.
    if (item.type === "mcpToolCall" && item.server === TOOLS_SERVER) return;
    const step = describeItem(item);
    if (!step) return;
    if (item.type === "fileChange") this.files.set(id, filePaths(item));
    const status: StepStatus = phase === "started" ? "running" : itemStatus(asString(item.status));
    this.emit({ type: "step", id: cut(id, 120), title: step.title, kind: step.kind, status, ...(phase === "completed" && step.detail ? { detail: cut(step.detail, 2000) } : {}) });
  }

  private plan(plan: unknown): void {
    if (!Array.isArray(plan)) return;
    const steps = plan.flatMap((entry): PlanStep[] => {
      const text = isRecord(entry) ? asString(entry.step) : undefined;
      if (!isRecord(entry) || !text) return [];
      return [{ text, status: entry.status === "completed" ? "completed" : entry.status === "inProgress" ? "in_progress" : "pending" }];
    });
    this.emit({ type: "plan", steps });
  }

  private tokenUsage(params: Record<string, unknown>, helper: boolean): void {
    const turnId = asString(params.turnId);
    if (!turnId || !isRecord(params.tokenUsage)) return;
    const read = (value: unknown): Tokens => (isRecord(value) ? { input: num(value.inputTokens), output: num(value.outputTokens) } : { input: 0, output: 0 });
    const total = read(params.tokenUsage.total);
    const last = read(params.tokenUsage.last);
    // The first update of a turn sets where it began: the thread's total before it.
    const base = this.tokens.get(turnId)?.base ?? { input: total.input - last.input, output: total.output - last.output };
    this.tokens.set(turnId, { base, latest: total, helper });
  }

  async request(method: string, params: unknown, id: string | number = ""): Promise<unknown> {
    const p = isRecord(params) ? params : {};
    const itemId = asString(p.itemId) ?? asString(p.callId) ?? "request";
    const ask = async (kind: StepKind, tool: string, title: string, summary: string, input: Record<string, unknown>, requestId = asString(p.approvalId) ?? itemId) => {
      if (this.io.signal.aborted) return null;
      const withdrawn = new AbortController();
      const key = String(id);
      this.asking.set(key, withdrawn);
      try {
        const decision = await this.io.askPermission({ requestId: cut(requestId, 120), tool, kind, title, summary: cut(summary || title, 2000), input }, withdrawn.signal);
        return this.io.signal.aborted ? null : decision;
      } finally {
        if (this.asking.get(key) === withdrawn) this.asking.delete(key);
      }
    };
    switch (method) {
      case "item/commandExecution/requestApproval": {
        const command = asString(p.command) ?? "";
        const decision = await ask("execute", "commandExecution", "Run a command", command || asString(p.reason) || "", { command, cwd: p.cwd ?? null, reason: p.reason ?? null });
        return { decision: decision === null ? "cancel" : decision.decision === "allow" ? "accept" : "decline" };
      }
      case "item/fileChange/requestApproval": {
        const files = this.files.get(itemId) ?? [];
        const decision = await ask("edit", "fileChange", files.length === 1 ? "Edit a file" : "Edit files", files.join("\n") || asString(p.reason) || "", { files, reason: p.reason ?? null, grantRoot: p.grantRoot ?? null });
        return { decision: decision === null ? "cancel" : decision.decision === "allow" ? "accept" : "decline" };
      }
      case "item/permissions/requestApproval": {
        const asked = isRecord(p.permissions) ? p.permissions : {};
        const decision = await ask("other", "permissions", "Allow more access", asString(p.reason) ?? JSON.stringify(asked), { permissions: asked, reason: p.reason ?? null }, `${itemId}:permissions`);
        const granted = Object.fromEntries(Object.entries(asked).filter(([, value]) => value !== null));
        return { permissions: decision?.decision === "allow" ? granted : {}, scope: "turn" };
      }
      case "execCommandApproval": {
        const command = Array.isArray(p.command) ? p.command.filter((part): part is string => typeof part === "string").join(" ") : "";
        const decision = await ask("execute", "execCommand", "Run a command", command, { command, cwd: p.cwd ?? null, reason: p.reason ?? null });
        return { decision: legacyDecision(decision) };
      }
      case "applyPatchApproval": {
        const files = isRecord(p.fileChanges) ? Object.keys(p.fileChanges) : [];
        const decision = await ask("edit", "applyPatch", files.length === 1 ? "Edit a file" : "Edit files", files.join("\n"), { files, reason: p.reason ?? null });
        return { decision: legacyDecision(decision) };
      }
      case "mcpServer/elicitation/request":
        return { action: "decline", content: null, _meta: null };
      default:
        throw new RpcError(-32601, `BotDesk doesn't handle ${method}`);
    }
  }
}

function legacyDecision(decision: { decision: "allow" | "deny"; message?: string } | null): unknown {
  if (decision === null) return "abort";
  return decision.decision === "allow" ? "approved" : { denied: { rejection: decision.message ?? "Denied in BotDesk." } };
}

function num(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

function itemStatus(status: string | undefined): StepStatus {
  if (status === "completed") return "succeeded";
  if (status === "failed" || status === "declined") return "failed";
  return "running";
}

function filePaths(item: Record<string, unknown>): string[] {
  return Array.isArray(item.changes) ? item.changes.map((change) => (isRecord(change) ? (asString(change.path) ?? "") : "")).filter(Boolean) : [];
}

/** A step for the items that are tool calls; null for messages, reasoning and the like. */
function describeItem(item: Record<string, unknown>): { title: string; kind: StepKind; detail?: string } | null {
  switch (item.type) {
    case "commandExecution": {
      const command = asString(item.command) ?? "";
      const actions = Array.isArray(item.commandActions) ? item.commandActions.map((a) => (isRecord(a) ? asString(a.type) : undefined)) : [];
      const kind: StepKind = actions.length > 0 && actions.every((a) => a === "read" || a === "listFiles") ? "read" : actions.length > 0 && actions.every((a) => a === "search") ? "search" : "execute";
      const output = asString(item.aggregatedOutput);
      const detail = item.status === "declined" ? "Declined" : output ? output.slice(-2000) : undefined;
      return { title: cut(`Run ${command.replace(/\s+/g, " ")}`, 200), kind, detail };
    }
    case "fileChange": {
      const changes = Array.isArray(item.changes) ? item.changes.filter(isRecord) : [];
      const deletes = changes.length > 0 && changes.every((c) => isRecord(c.kind) && c.kind.type === "delete");
      const paths = filePaths(item);
      return { title: cut(`${deletes ? "Delete" : "Edit"} ${paths.join(", ") || "files"}`, 200), kind: deletes ? "delete" : "edit", detail: item.status === "declined" ? "Declined" : undefined };
    }
    case "mcpToolCall":
      return { title: cut(`${asString(item.server) ?? "MCP"}: ${asString(item.tool) ?? "tool"}`, 200), kind: "other" };
    case "dynamicToolCall":
      return { title: cut(asString(item.tool) ?? "Tool", 200), kind: "other" };
    case "webSearch": {
      const query = asString(item.query);
      return { title: cut(query ? `Search the web for ${query}` : "Search the web", 200), kind: "fetch" };
    }
    default:
      return null;
  }
}
