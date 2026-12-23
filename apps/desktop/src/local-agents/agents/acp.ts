/*
 * A client for the Agent Client Protocol v1 (newline JSON-RPC 2.0 over stdio), used for OpenCode
 * (`opencode acp`), Antigravity (`agy acp`) and Copilot CLI (`copilot --acp --stdio`). BotDesk is
 * the client: it starts a session in the bot's folder, sends the prompt, turns `session/update`
 * into turn events and relays `session/request_permission` to the server. It offers no file
 * system or terminal of its own, so `fs/*` and `terminal/*` are refused. The bot's own tools are an
 * MCP server of the session, for the agents that take one over HTTP.
 */
import { isBotToolName, TOOLS_SERVER, toolsEndpoint, withToolInstructions } from "../bot-tools";
import { WAIT_MS } from "../checks";
import { startMcpServer } from "../mcp-server";
import { RpcError, type JsonRpcPeer } from "../process/json-rpc";
import { STEP_KINDS, type AgentId, type AgentModel, type PermissionDecision, type PlanStep, type StepKind, type StepStatus, type TurnEvent } from "../types";
import {
  agentResult,
  asString,
  cut,
  DETECT_TIMEOUTS,
  errorMessage,
  isRecord,
  lastLine,
  readVersion,
  startRpcProgram,
  withTempFolder,
  withTimeout,
  type AgentAdapter,
  type AgentEnv,
  type DetectTimeouts,
  type RpcProgram,
  type TurnInput,
  type TurnIO,
  type TurnResult,
} from "./adapter";

export interface AcpAgentSpec {
  id: AgentId;
  name: string;
  /** Program names to look for, the first preferred. */
  programs: readonly string[];
  /** Arguments that start its ACP server on stdio. */
  args: readonly string[];
  signInCommand: string;
  /** Skips files that look like the program but aren't (VS Code's copilot shim). */
  reject?: (path: string) => boolean;
  /** Extra environment for the program (OpenCode's permission config). */
  env?: Record<string, string>;
  /** How long a call of a bot's tool may wait before "not done yet", for an agent that gives up on longer ones. */
  toolHoldMs?: number;
  /** Extra environment that hands the agent the bot's tools; null when this version takes them through ACP like the others. */
  toolsEnv?: (version: string | null, server: { url: string; timeoutMs: number }) => Record<string, string> | null;
  /** Its providers may list their models after a session starts, and it says so then (`config_option_update`). */
  modelsComeLate?: boolean;
  /** What to tell the person about this version when it works but could do better; null when there's nothing. */
  advice?: (version: string | null) => string | null;
  /** It asks before every MCP tool, so the app answers for the bot's own: BotDesk's server decides those. */
  asksForBotTools?: boolean;
}

export const PROTOCOL_VERSION = 1;
const AUTH_REQUIRED = -32000;
const REQUEST_MS = 30_000;
const STOP_WAIT_MS = 5_000;

export function createAcpAdapter(spec: AcpAgentSpec, { timeouts = DETECT_TIMEOUTS }: { timeouts?: DetectTimeouts } = {}): AgentAdapter {
  const base = { id: spec.id, name: spec.name, signInCommand: spec.signInCommand };
  const start = (
    env: AgentEnv,
    exe: string,
    cwd: string,
    { extraEnv, ...handlers }: { extraEnv?: Record<string, string> | null; onNotification?: (method: string, params: unknown) => void; onRequest?: (method: string, params: unknown) => Promise<unknown> } = {},
  ) => startRpcProgram(env, { command: exe, args: spec.args, cwd, env: { ...env.env, ...spec.env, ...extraEnv } }, { jsonrpcField: true, ...handlers });

  async function detect(env: AgentEnv) {
    const exe = await env.findExecutable(spec.programs, spec.reject);
    if (!exe) return agentResult(base, { status: "not_installed" });
    const version = await readVersion(env, exe, timeouts.versionMs);
    if ("error" in version) return agentResult(base, { status: "error", detail: version.error });
    const found = { version: version.version };
    return withTempFolder(env.tmpDir, async (cwd) => {
      /** Each session's newest model list since it started. */
      const changed = new Map<string, AgentModel[]>();
      const program = start(env, exe, cwd, {
        onNotification: (method, params) => {
          if (method !== "session/update" || !isRecord(params) || !isRecord(params.update) || params.update.sessionUpdate !== "config_option_update") return;
          const id = asString(params.sessionId);
          const { models, select } = readSessionModels(params.update);
          if (id && select) changed.set(id, models);
        },
      });
      try {
        const session = await withTimeout(
          (async () => {
            await initialize(program.peer, env.appVersion);
            return program.peer.request("session/new", { cwd, mcpServers: [] }, { timeoutMs: REQUEST_MS });
          })(),
          timeouts.probeMs,
          `${spec.name} didn't start a session in time.`,
        );
        if (spec.modelsComeLate) await new Promise((resolve) => setTimeout(resolve, timeouts.modelsMs));
        const id = isRecord(session) ? asString(session.sessionId) : undefined;
        const models = (id ? changed.get(id) : undefined) ?? readSessionModels(session).models;
        return agentResult(base, { ...found, status: "ready", detail: spec.advice?.(version.version) ?? undefined, models });
      } catch (error) {
        if (error instanceof RpcError && error.code === AUTH_REQUIRED) {
          return agentResult(base, { ...found, status: "signed_out", detail: `Not signed in. Run \`${spec.signInCommand}\` in a terminal.` });
        }
        return agentResult(base, { ...found, status: "error", detail: `Couldn't start a session: ${errorMessage(error)}` });
      } finally {
        await program.close();
      }
    });
  }

  async function runTurn({ turn, folder, env, version }: TurnInput, io: TurnIO): Promise<TurnResult> {
    const exe = await env.findExecutable(spec.programs, spec.reject);
    if (!exe) return { status: "failed", reply: "", error: `${spec.name} isn't installed on this computer any more.` };
    const state = new AcpTurn(io, spec.asksForBotTools === true);
    const mcp = io.tools ? await startMcpServer({ [TOOLS_SERVER]: toolsEndpoint(io.tools, { holdMs: spec.toolHoldMs }) }) : null;
    const toolsUrl = mcp?.urls[TOOLS_SERVER] ?? null;
    const toolsEnv = (toolsUrl && spec.toolsEnv?.(version, { url: toolsUrl, timeoutMs: WAIT_MS })) || null;
    const program = start(env, exe, folder, {
      extraEnv: toolsEnv,
      onNotification: (method, params) => {
        if (method === "session/update") state.update(params);
      },
      onRequest: (method, params) => {
        if (method === "session/request_permission") return state.permission(params);
        return Promise.reject(new RpcError(-32601, `BotDesk doesn't offer ${method}`));
      },
    });
    try {
      return await drive(program, state, { turn, folder, env, toolsUrl, toolsGiven: toolsEnv !== null }, io);
    } catch (error) {
      if (io.signal.aborted) return { status: "cancelled", reply: state.reply(), ...state.session() };
      const why = error instanceof RpcError ? error.message : lastLine(program.stderrTail()) || errorMessage(error);
      return { status: "failed", reply: state.reply(), error: cut(`${spec.name}: ${why}`, 2000), ...state.session() };
    } finally {
      await program.close();
      await mcp?.close();
    }
  }

  async function drive(program: RpcProgram, state: AcpTurn, { turn, folder, env, toolsUrl, toolsGiven }: DriveInput, io: TurnIO): Promise<TurnResult> {
    const { peer } = program;
    const signal = io.signal;
    const capabilities = await initialize(peer, env.appVersion, signal);
    const hasTools = toolsUrl !== null && (toolsGiven || capabilities.httpMcp);
    const mcpServers = toolsUrl && hasTools && !toolsGiven ? [{ type: "http", name: TOOLS_SERVER, url: toolsUrl, headers: [] }] : [];
    if (toolsUrl && !hasTools) io.emit({ type: "status", text: `This version of ${spec.name} can't use BotDesk's tools, so this turn runs without them.` });
    let session: unknown;
    let sessionId: string | undefined;
    if (turn.resumeSessionId) {
      if (!capabilities.loadSession) return { status: "failed", reply: "", error: `${spec.name} can't continue sessions.`, resumeFailed: true };
      try {
        // The agent replays the session's history as session/update first; state ignores it until it's ready.
        session = await peer.request("session/load", { sessionId: turn.resumeSessionId, cwd: folder, mcpServers }, { timeoutMs: REQUEST_MS, signal });
      } catch (error) {
        if (error instanceof RpcError) return { status: "failed", reply: "", error: cut(`${spec.name} couldn't continue the session: ${error.message}`, 2000), resumeFailed: true };
        throw error;
      }
      sessionId = turn.resumeSessionId;
    } else {
      session = await peer.request("session/new", { cwd: folder, mcpServers }, { timeoutMs: REQUEST_MS, signal });
      sessionId = isRecord(session) ? asString(session.sessionId) : undefined;
    }
    if (!sessionId) throw new Error("It didn't start a session.");
    state.listen(sessionId);
    if (capabilities.loadSession) io.emit({ type: "session", id: sessionId }); // only one it can go on with

    if (turn.model !== "default") {
      const { select } = readSessionModels(session);
      if (select?.kind === "config") await peer.request("session/set_config_option", { sessionId, configId: select.configId, value: turn.model }, { timeoutMs: REQUEST_MS, signal });
      else if (select?.kind === "legacy") await peer.request("session/set_model", { sessionId, modelId: turn.model }, { timeoutMs: REQUEST_MS, signal });
      else throw new Error(`It offers no way to choose the model "${turn.model}".`);
    }

    const instructions = withToolInstructions(turn.instructions, hasTools ? io.tools : null);
    const text = instructions ? `${instructions}\n\n${turn.prompt}` : turn.prompt;
    const prompt = peer.request("session/prompt", { sessionId, prompt: [{ type: "text", text }] });
    const stopped = new Promise<"stopped">((resolve) => {
      if (signal.aborted) resolve("stopped");
      signal.addEventListener("abort", () => resolve("stopped"), { once: true });
    });
    const outcome = await Promise.race([prompt, stopped]);
    if (outcome === "stopped") {
      peer.notify("session/cancel", { sessionId });
      await Promise.race([prompt.catch(() => undefined), new Promise((resolve) => setTimeout(resolve, STOP_WAIT_MS))]);
      return { status: "cancelled", reply: state.reply(), ...state.session() };
    }
    const stopReason = isRecord(outcome) ? asString(outcome.stopReason) : undefined;
    if (stopReason === "cancelled") return { status: "cancelled", reply: state.reply(), ...state.session() };
    return { status: "succeeded", reply: state.reply(), ...state.session() };
  }

  return { id: spec.id, name: spec.name, detect: (env) => detect(env).catch((error) => agentResult(base, { status: "error", detail: `The check failed: ${errorMessage(error)}` })), runTurn };
}

interface DriveInput extends Omit<TurnInput, "version"> {
  /** The bot's tools' local server; null without tools. */
  toolsUrl: string | null;
  /** The agent already has that server from its environment. */
  toolsGiven: boolean;
}

async function initialize(peer: JsonRpcPeer, appVersion: string, signal?: AbortSignal): Promise<{ loadSession: boolean; httpMcp: boolean }> {
  const answer = await peer.request(
    "initialize",
    {
      protocolVersion: PROTOCOL_VERSION,
      clientCapabilities: { fs: { readTextFile: false, writeTextFile: false }, terminal: false },
      clientInfo: { name: "botdesk", title: "BotDesk", version: appVersion || "0.0.0" },
    },
    { timeoutMs: REQUEST_MS, signal },
  );
  const capabilities = isRecord(answer) && isRecord(answer.agentCapabilities) ? answer.agentCapabilities : {};
  const mcp = isRecord(capabilities.mcpCapabilities) ? capabilities.mcpCapabilities : {};
  return { loadSession: capabilities.loadSession === true, httpMcp: mcp.http === true };
}

type ModelSelect = { kind: "config"; configId: string } | { kind: "legacy" };

/** The models a session offers: its `configOptions` entry of category "model", or the older `models` list. */
export function readSessionModels(session: unknown): { models: AgentModel[]; select?: ModelSelect } {
  if (!isRecord(session)) return { models: [] };
  if (Array.isArray(session.configOptions)) {
    const option = session.configOptions.find((o) => isRecord(o) && o.category === "model") ?? session.configOptions.find((o) => isRecord(o) && o.id === "model");
    const configId = isRecord(option) ? asString(option.id) : undefined;
    if (isRecord(option) && configId) return { models: flattenOptions(option.options), select: { kind: "config", configId } };
  }
  if (isRecord(session.models) && Array.isArray(session.models.availableModels)) {
    const models = session.models.availableModels
      .map((m) => (isRecord(m) && asString(m.modelId) ? { id: asString(m.modelId) as string, name: asString(m.name) || (asString(m.modelId) as string) } : null))
      .filter((m): m is AgentModel => m !== null);
    return { models, select: { kind: "legacy" } };
  }
  return { models: [] };
}

/** Select options, flat or in groups. */
function flattenOptions(options: unknown): AgentModel[] {
  if (!Array.isArray(options)) return [];
  return options.flatMap((option): AgentModel[] => {
    if (!isRecord(option)) return [];
    if (Array.isArray(option.options)) return flattenOptions(option.options);
    const value = asString(option.value);
    return value ? [{ id: value, name: asString(option.name) || value }] : [];
  });
}

function stepKind(kind: unknown): StepKind {
  return typeof kind === "string" && (STEP_KINDS as readonly string[]).includes(kind) ? (kind as StepKind) : "other";
}

function stepStatus(status: unknown): StepStatus {
  if (status === "completed") return "succeeded";
  if (status === "failed") return "failed";
  return "running";
}

/** The command, file or address in a tool call's input, for a person to read. */
function inputSummary(input: Record<string, unknown>): string {
  for (const key of ["command", "cmd", "filePath", "file_path", "path", "url", "query", "pattern"]) {
    const value = input[key];
    if (typeof value === "string" && value) return value;
    if (Array.isArray(value) && value.every((part) => typeof part === "string")) return value.join(" ");
  }
  return "";
}

function contentText(content: unknown): string {
  if (!Array.isArray(content)) return "";
  return content
    .map((item) => {
      if (!isRecord(item)) return "";
      if (item.type === "content" && isRecord(item.content) && item.content.type === "text") return asString(item.content.text) ?? "";
      if (item.type === "diff") return `Changed ${asString(item.path) ?? "a file"}`;
      return "";
    })
    .filter(Boolean)
    .join("\n");
}

interface ToolCall {
  title: string;
  kind: StepKind;
  status: StepStatus;
  input: Record<string, unknown>;
}

/** One ACP session during a turn: its updates as events, and its permission questions. */
class AcpTurn {
  private sessionId: string | undefined;
  private collected = "";
  private afterTool = false;
  private readonly calls = new Map<string, ToolCall>();
  private readonly asked = new Map<string, number>();
  /** Calls of the bot's own tools: they get no step, because BotDesk's server records them. */
  private readonly botCalls = new Set<string>();

  constructor(
    private readonly io: TurnIO,
    private readonly answersForBotTools: boolean,
  ) {}

  /** From now on, updates for this session count (the replay of a loaded session came before). */
  listen(sessionId: string): void {
    this.sessionId = sessionId;
  }

  session(): { sessionId?: string } {
    return this.sessionId ? { sessionId: this.sessionId } : {};
  }

  reply(): string {
    return this.collected;
  }

  private emit(event: TurnEvent): void {
    this.io.emit(event);
  }

  update(params: unknown): void {
    if (!this.sessionId || !isRecord(params) || params.sessionId !== this.sessionId || !isRecord(params.update)) return;
    const update = params.update;
    switch (update.sessionUpdate) {
      case "agent_message_chunk": {
        const text = isRecord(update.content) && update.content.type === "text" ? asString(update.content.text) : undefined;
        if (!text) return;
        const gap = this.afterTool && this.collected && !/\s$/.test(this.collected) ? "\n\n" : "";
        this.afterTool = false;
        this.collected += gap + text;
        return this.emit({ type: "text", text: gap + text });
      }
      case "tool_call":
      case "tool_call_update":
        return this.toolCall(update);
      case "plan": {
        if (!Array.isArray(update.entries)) return;
        const steps = update.entries.flatMap((entry): PlanStep[] => {
          const text = isRecord(entry) ? asString(entry.content) : undefined;
          if (!isRecord(entry) || !text) return [];
          return [{ text, status: entry.status === "completed" || entry.status === "in_progress" ? entry.status : "pending" }];
        });
        return this.emit({ type: "plan", steps });
      }
    }
  }

  /**
   * Whether this is a call of one of the bot's own tools. The title must be exactly the tool's name and the
   * kind the one MCP tools have: some agents let the model write a command's title.
   */
  private isBotCall(id: string, title: unknown, kind: unknown): boolean {
    if (this.botCalls.has(id)) return true;
    const yes = this.io.tools !== null && typeof title === "string" && (kind === undefined || kind === null || kind === "other") && isBotToolName(title, this.io.tools.list);
    if (yes) this.botCalls.add(id);
    return yes;
  }

  private toolCall(update: Record<string, unknown>): void {
    const id = asString(update.toolCallId);
    if (!id) return;
    const known = this.calls.get(id);
    if (!known && this.isBotCall(id, update.title, update.kind)) {
      this.afterTool = true;
      return;
    }
    const call: ToolCall = {
      title: cut(asString(update.title) ?? known?.title ?? "Tool", 200),
      kind: update.kind !== undefined ? stepKind(update.kind) : (known?.kind ?? "other"),
      status: update.status !== undefined ? stepStatus(update.status) : (known?.status ?? "running"),
      input: isRecord(update.rawInput) ? update.rawInput : (known?.input ?? {}),
    };
    this.calls.set(id, call);
    this.afterTool = true;
    if (known && known.status === call.status && known.title === call.title) return;
    const detail = call.status !== "running" ? contentText(update.content) : "";
    this.emit({ type: "step", id: cut(id, 120), title: call.title, kind: call.kind, status: call.status, ...(detail ? { detail: cut(detail, 2000) } : {}) });
  }

  async permission(params: unknown): Promise<unknown> {
    const cancelled = { outcome: { outcome: "cancelled" } };
    if (!isRecord(params) || !isRecord(params.toolCall) || this.io.signal.aborted) return cancelled;
    const toolCall = params.toolCall;
    const id = asString(toolCall.toolCallId) ?? "permission";
    const known = this.calls.get(id);
    const options = Array.isArray(params.options) ? params.options.filter(isRecord) : [];
    const allowOnce = asString(options.find((option) => option.kind === "allow_once")?.optionId);
    if (this.answersForBotTools && !known && allowOnce && this.isBotCall(id, toolCall.title, toolCall.kind)) return { outcome: { outcome: "selected", optionId: allowOnce } };
    const kind = toolCall.kind !== undefined ? stepKind(toolCall.kind) : (known?.kind ?? "other");
    const title = cut(asString(toolCall.title) ?? known?.title ?? "Use a tool", 200);
    const rawInput = isRecord(toolCall.rawInput) ? toolCall.rawInput : (known?.input ?? {});
    // The files it would touch, so BotDesk can tell when they're an AI tool's settings.
    const locations = Array.isArray(toolCall.locations) ? toolCall.locations.flatMap((place) => (isRecord(place) && typeof place.path === "string" ? [place.path] : [])) : [];
    const input = locations.length > 0 && rawInput.locations === undefined ? { ...rawInput, locations } : rawInput;
    // The same tool call asking again is a new question.
    const times = (this.asked.get(id) ?? 0) + 1;
    this.asked.set(id, times);

    const aborted = new Promise<null>((resolve) => this.io.signal.addEventListener("abort", () => resolve(null), { once: true }));
    const decision: PermissionDecision | null = await Promise.race([
      this.io.askPermission({ requestId: cut(times === 1 ? id : `${id}#${times}`, 120), tool: kind, kind, title, summary: cut(inputSummary(input) || title, 2000), input }),
      aborted,
    ]);
    if (decision === null || this.io.signal.aborted) return cancelled;

    // Never "allow_always": BotDesk's policy decides every call.
    const reject = options.find((o) => o.kind === "reject_once") ?? options.find((o) => o.kind === "reject_always");
    const optionId = decision.decision === "allow" ? allowOnce : asString(reject?.optionId);
    return optionId ? { outcome: { outcome: "selected", optionId } } : cancelled;
  }
}
