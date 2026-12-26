/*
 * Claude Code, driven as `claude -p` with stream-json output (ADR 0033 §6). Its permission prompts
 * go to a local MCP tool (permission-mcp.ts), which asks BotDesk's server, and the bot's own tools are
 * a second MCP server beside it (bot-tools.ts). The prompt goes in on stdin, and the bot's instructions
 * and the MCP servers' secret addresses in temp files: none is ever on the command line.
 */
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { TOOLS_SERVER, toolsEndpoint, withToolInstructions } from "../bot-tools";
import { WAIT_MS } from "../checks";
import { startMcpServer, type McpEndpoint } from "../mcp-server";
import { PERMISSION_SERVER, PERMISSION_TOOL, permissionEndpoint, type PermissionResult } from "../permission-mcp";
import { readLines } from "../process/lines";
import type { Exit, RunningProcess } from "../process/spawn";
import { BROWSERS_FOLDER } from "../tool-settings";
import type { AgentModel, PlanLimit, PlanStep, StepKind, TurnEvent, Usage } from "../types";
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
  parseJsonObject,
  readVersion,
  runProgram,
  withTempFolder,
  type AgentAdapter,
  type AgentEnv,
  type DetectTimeouts,
  type TurnInput,
  type TurnIO,
  type TurnResult,
} from "./adapter";

const BASE = { id: "claude-code", name: "Claude Code", signInCommand: "claude" } as const;
const PROGRAMS = ["claude"];

/** Claude Code takes these aliases for its current models. */
export const CLAUDE_MODELS: AgentModel[] = [
  { id: "sonnet", name: "Sonnet" },
  { id: "opus", name: "Opus" },
  { id: "haiku", name: "Haiku" },
  { id: "fable", name: "Fable" },
];

/**
 * Quiet for this long after its answer, or after it was stopped, Claude Code won't end by itself: something it
 * started may never end.
 */
const EXIT_GRACE_MS = 30_000;

export function createClaudeCodeAdapter({ timeouts = DETECT_TIMEOUTS, exitGraceMs = EXIT_GRACE_MS }: { timeouts?: DetectTimeouts; exitGraceMs?: number } = {}): AgentAdapter {
  return {
    id: BASE.id,
    name: BASE.name,
    detect: (env) => detect(env, timeouts).catch((error) => agentResult(BASE, { status: "error", detail: `The check failed: ${errorMessage(error)}` })),
    runTurn: (input, io) => runTurn(input, io, exitGraceMs),
  };
}

async function detect(env: AgentEnv, timeouts: DetectTimeouts) {
  const exe = await env.findExecutable(PROGRAMS);
  if (!exe) return agentResult(BASE, { status: "not_installed" });
  const version = await readVersion(env, exe, timeouts.versionMs);
  if ("error" in version) return agentResult(BASE, { status: "error", detail: version.error });

  const status = await runProgram(env, exe, ["auth", "status"], timeouts.signInMs);
  const found = { version: version.version };
  if (status.timedOut) return agentResult(BASE, { ...found, status: "error", detail: "`claude auth status` didn't answer in time." });
  const auth = parseJsonObject(status.stdout);
  if (!auth || typeof auth.loggedIn !== "boolean") return agentResult(BASE, { ...found, status: "error", detail: "Couldn't read what `claude auth status` said." });

  // In -p mode an ANTHROPIC_API_KEY in the environment always wins over the plan.
  const envKey = Boolean(env.env.ANTHROPIC_API_KEY);
  const method = asString(auth.authMethod);
  if (auth.loggedIn && status.code === 0) {
    const usesApiKey = envKey || method === "api_key";
    const detail = envKey
      ? "ANTHROPIC_API_KEY is set for this app, so that key is billed instead of your plan."
      : method === "claude.ai"
        ? "Signed in with your Claude plan"
        : method === "api_key"
          ? "Using an API key"
          : `Signed in${method ? ` (${method})` : ""}`;
    return agentResult(BASE, { ...found, status: "ready", detail, usesApiKey, models: CLAUDE_MODELS });
  }
  if (envKey) return agentResult(BASE, { ...found, status: "ready", detail: "Using ANTHROPIC_API_KEY from this app's environment", usesApiKey: true, models: CLAUDE_MODELS });
  return agentResult(BASE, { ...found, status: "signed_out", detail: "Not signed in. Run `claude` in a terminal, then /login." });
}

/* ---------- Tools: what Claude Code's tool calls are called in BotDesk ---------- */

export interface ToolDescription {
  kind: StepKind;
  /** "Run a command": what a permission question is about. */
  action: string;
  /** "npm test": the command, file or query. */
  subject: string;
  /** "Run npm test": a step's title in the chat. */
  stepTitle: string;
}

const KIND: Record<string, StepKind> = {
  Bash: "execute",
  Edit: "edit",
  Write: "edit",
  MultiEdit: "edit",
  NotebookEdit: "edit",
  Read: "read",
  Glob: "read",
  Grep: "read",
  LS: "read",
  WebFetch: "fetch",
  WebSearch: "fetch",
};

export function describeClaudeTool(name: string, input: Record<string, unknown>): ToolDescription {
  const text = (key: string) => asString(input[key]) ?? "";
  const kind = KIND[name] ?? "other";
  const make = (action: string, subject: string, verb: string): ToolDescription => ({
    kind,
    action,
    subject: cut(subject, 2000),
    stepTitle: cut(subject ? `${verb} ${subject.replace(/\s+/g, " ")}` : action, 200),
  });
  switch (name) {
    case "Bash":
      return make("Run a command", text("command"), "Run");
    case "Read":
      return make("Read a file", text("file_path"), "Read");
    case "Edit":
    case "MultiEdit":
      return make("Edit a file", text("file_path"), "Edit");
    case "Write":
      return make("Write a file", text("file_path"), "Write");
    case "NotebookEdit":
      return make("Edit a notebook", text("notebook_path"), "Edit");
    case "Glob":
      return make("Find files", text("pattern"), "Find");
    case "Grep":
      return make("Search files", text("pattern"), "Search for");
    case "LS":
      return make("List a folder", text("path"), "List");
    case "WebFetch":
      return make("Fetch a web page", text("url"), "Fetch");
    case "WebSearch":
      return make("Search the web", text("query"), "Search the web for");
    default:
      return { kind, action: cut(`Use ${name}`, 200), subject: cut(JSON.stringify(input), 300), stepTitle: cut(name, 200) };
  }
}

/** Claude Code's to-do list, sent whole each time. */
const TODO_TOOL = "TodoWrite";

/** How Claude Code looks up its own rarer tools, the web among them. It reads nothing of the computer, so it's no step. */
const TOOL_SEARCH = "ToolSearch";

/**
 * Tools that do nothing here but promise something: a question in Claude Code's own window, which nobody sees (the
 * bot asks in its reply), and wake-ups and reminders that end with the program, right after its answer.
 */
const TOOLS_OFF = ["AskUserQuestion", "ScheduleWakeup", "CronCreate"];
/** Also when it doesn't ask before it reads: where the bots' browser keeps the person's sign-ins (ADR 0064). */
const PLACES_OFF = ["Read", "Edit"].map((what) => `${what}(//**/${BROWSERS_FOLDER}/**)`);

function readTodos(input: unknown): PlanStep[] {
  if (!isRecord(input) || !Array.isArray(input.todos)) return [];
  return input.todos.flatMap((todo): PlanStep[] => {
    const text = isRecord(todo) ? asString(todo.content) : undefined;
    if (!isRecord(todo) || !text) return [];
    return [{ text, status: todo.status === "completed" || todo.status === "in_progress" ? todo.status : "pending" }];
  });
}

/* ---------- A turn ---------- */

/** From here on, a resumed session keeps its first system prompt unless `--system-prompt-snapshot off` says no. */
const PROMPT_SNAPSHOT_SINCE = [2, 1, 257];

/** From here on, Claude Code can be told not to open the files a prompt names with @ by itself. */
const FILE_MENTIONS_SINCE = [2, 1, 299];

async function runTurn({ turn, folder, env, version }: TurnInput, io: TurnIO, exitGraceMs: number): Promise<TurnResult> {
  const exe = await env.findExecutable(PROGRAMS);
  if (!exe) return { status: "failed", reply: "", error: "Claude Code isn't installed on this computer any more." };
  if (!isAtLeast(version, FILE_MENTIONS_SINCE) && turn.prompt.includes("@")) {
    // It may do that before its first tool call, so the server counts files as read from the start (ADR 0042).
    io.emit({ type: "step", id: "file-mentions", title: "Open files named with @", kind: "read", status: "succeeded", detail: "This version of Claude Code opens them by itself. Update it to ask less often before it uses the web." });
  }
  return withTempFolder(env.tmpDir, async (temp) => {
    let asked = 0;
    const permission = permissionEndpoint(async (request, withdrawn): Promise<PermissionResult> => {
      const tool = describeClaudeTool(request.tool_name, request.input);
      const decision = await io.askPermission({
        requestId: request.tool_use_id ?? `permission-${++asked}`,
        tool: request.tool_name,
        kind: tool.kind,
        title: tool.action,
        summary: tool.subject || tool.action,
        input: request.input,
      }, withdrawn);
      return decision.decision === "allow" ? { behavior: "allow", updatedInput: request.input } : { behavior: "deny", message: decision.message ?? "Denied in BotDesk." };
    });
    const mcp = await startMcpServer<string>({ [PERMISSION_SERVER]: permission, ...(io.tools ? { [TOOLS_SERVER]: toolsEndpoint(io.tools) } : {}) } satisfies Record<string, McpEndpoint>);
    try {
      const mcpConfig = join(temp, "mcp.json");
      // `timeout` covers a whole call and how long it may stay quiet: a person may take a while to answer.
      const server = (name: string) => ({ type: "http", url: mcp.urls[name], timeout: WAIT_MS });
      const mcpServers = {
        [PERMISSION_SERVER]: server(PERMISSION_SERVER),
        // alwaysLoad: the bot's tools are in front of the model, not behind a tool search. The server sends about 40 at most.
        ...(io.tools ? { [TOOLS_SERVER]: { ...server(TOOLS_SERVER), alwaysLoad: true } } : {}),
      };
      await writeFile(mcpConfig, JSON.stringify({ mcpServers }), "utf8");
      const args = ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages"];
      if (turn.model !== "default") args.push("--model", turn.model);
      args.push("--permission-mode", turn.securityLevel === "read-only" ? "plan" : "default");
      args.push("--permission-prompt-tool", `mcp__${PERMISSION_SERVER}__${PERMISSION_TOOL}`, "--mcp-config", mcpConfig, "--strict-mcp-config");
      // BotDesk's own policy decides the bot's tools, so Claude Code doesn't ask about them a second time.
      if (io.tools) args.push("--allowedTools", `mcp__${TOOLS_SERVER}`);
      args.push("--disallowedTools", [...TOOLS_OFF, ...PLACES_OFF].join(","));
      // No user, project or local settings files: their allow rules and hooks would act without asking BotDesk,
      // and the agent could write one into its own folder for its next turn. Sign-in isn't a setting: it still works.
      args.push("--setting-sources", "");
      const instructionsText = withToolInstructions(turn.instructions, io.tools);
      if (instructionsText) {
        const instructions = join(temp, "instructions.md");
        await writeFile(instructions, instructionsText, "utf8");
        args.push("--append-system-prompt-file", instructions);
        // They carry today's date and what the bot remembers, so a continued session needs the new ones.
        if (isAtLeast(version, PROMPT_SNAPSHOT_SINCE)) args.push("--system-prompt-snapshot", "off");
      }
      if (turn.resumeSessionId) args.push("--resume", turn.resumeSessionId);
      return await runClaude(env, exe, args, folder, turn, io, exitGraceMs);
    } finally {
      await mcp.close();
    }
  });
}

async function runClaude(env: AgentEnv, exe: string, args: string[], folder: string, turn: TurnInput["turn"], io: TurnIO, exitGraceMs: number): Promise<TurnResult> {
  const child = env.spawn({
    command: exe,
    args,
    cwd: folder,
    env: {
      ...env.env,
      // A person may take a while to answer an Approval: neither the call nor the quiet while it waits may end it first.
      MCP_TOOL_TIMEOUT: String(WAIT_MS),
      CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT: "0",
      // The to-do list shows in the chat as the bot's plan. Newer models only get it when asked for, and as
      // TodoWrite (the whole list each time) rather than one Task tool call per line.
      CLAUDE_CODE_ENABLE_TODO_TOOLS: "1",
      CLAUDE_CODE_ENABLE_TASKS: "0",
      // A continued session waits for our prompt. With this on, it would first go on with what it was cut off
      // in, before it reads what BotDesk already did for it.
      CLAUDE_CODE_RESUME_INTERRUPTED_TURN: undefined,
      // Chat text like "@.env" would put that file in front of the model without a tool call, so without
      // BotDesk knowing. This way Claude Code has to open it with a tool like any other file.
      CLAUDE_CODE_DISABLE_FILE_MENTIONS: "1",
    },
  });
  const stream = new ClaudeStream(io);
  let stderr = "";
  child.stderr.setEncoding("utf8").on("data", (chunk: string) => {
    stderr = (stderr + chunk).slice(-4_000);
  });
  const end = endOf(child, { graceMs: exitGraceMs, isBusy: () => !io.signal.aborted && stream.isBusy });
  readLines(child.stdout, (line) => {
    stream.line(line);
    if (stream.result) end.isDue(); // each word after its answer gives it the whole time again
  });
  child.stdin.end(turn.prompt);
  const stop = () => {
    void child.stop();
    end.isDue();
  };
  if (io.signal.aborted) stop();
  io.signal.addEventListener("abort", stop, { once: true });
  const exit = await end.reached;
  io.signal.removeEventListener("abort", stop);

  if (io.signal.aborted) return { status: "cancelled", reply: stream.reply(), sessionId: stream.sessionId };
  const result = stream.result;
  if (result && !result.isError) return { status: "succeeded", reply: stream.reply(), sessionId: stream.sessionId, ...(stream.usage ? { usage: stream.usage } : {}) };
  if (turn.resumeSessionId && !stream.started && /no conversation found|session.*not found/i.test(stderr)) {
    return { status: "failed", reply: "", error: "The Claude Code session to continue is gone.", resumeFailed: true };
  }
  const why = result?.text || lastLine(stderr) || (exit?.error ? `It couldn't start: ${exit.error}` : exit ? `It stopped with exit code ${exit.code}.` : "It didn't end.");
  return { status: "failed", reply: stream.reply(), error: cut(`Claude Code: ${why}`, 2000), sessionId: stream.sessionId, ...(stream.limit ? { limit: stream.limit } : {}) };
}

/**
 * The program's end, however long it works. Once its end `isDue` it gets `graceMs` more, unless it `isBusy`; then
 * its process tree is ended, and nobody waits for it any longer: null when even that didn't end it.
 */
function endOf(child: RunningProcess, { graceMs, isBusy }: { graceMs: number; isBusy: () => boolean }): { reached: Promise<Exit | null>; isDue: () => void } {
  let timer: NodeJS.Timeout | undefined;
  let giveUp: () => void = () => undefined;
  const givenUp = new Promise<null>((resolve) => (giveUp = () => resolve(null)));
  const isDue = () => {
    clearTimeout(timer);
    timer = setTimeout(() => (isBusy() ? isDue() : void child.stop().then(giveUp)), graceMs);
  };
  return { reached: Promise.race([child.exited, givenUp]).finally(() => clearTimeout(timer)), isDue };
}

/** The plan's limit in a `rate_limit_event`; null when it isn't reached, when paid usage goes on past it, or when waiting wouldn't help (it asks to buy credits). */
function readLimit(info: unknown): PlanLimit | null {
  if (!isRecord(info) || info.status !== "rejected" || info.isUsingOverage === true || info.errorCode === "credits_required") return null;
  const type = asString(info.rateLimitType) ?? "";
  return { resetsAt: isoTime(info.resetsAt), name: type === "five_hour" ? "session" : type.startsWith("seven_day") ? "weekly" : "plan" };
}

/** Reads Claude Code's stream-json output into turn events and a result. */
class ClaudeStream {
  sessionId: string | undefined;
  usage: Usage | undefined;
  result: { isError: boolean; text: string } | undefined;
  /** The plan's limit, when the last word about it was that it's reached. */
  limit: PlanLimit | null = null;
  /** Claude Code said hello (system/init): it got past loading the session. */
  started = false;
  private streamed = false;
  private newMessage = false;
  private collected = "";
  private readonly steps = new Map<string, { title: string; kind: StepKind }>();
  /** Tool calls that get no step: BotDesk's server records its own tools, a plan shows as the plan, and a tool search is Claude Code's own business. */
  private readonly quiet = new Set<string>();
  /** Tool calls without an answer yet, perhaps because a person is asked. */
  private readonly open = new Set<string>();

  constructor(private readonly io: TurnIO) {}

  get isBusy(): boolean {
    return this.open.size > 0;
  }

  reply(): string {
    return this.result && !this.result.isError && this.result.text ? this.result.text : this.collected;
  }

  line(line: string): void {
    let message: unknown;
    try {
      message = JSON.parse(line);
    } catch {
      return;
    }
    if (!isRecord(message)) return;
    switch (message.type) {
      case "system":
        if (message.subtype === "init") {
          this.started = true;
          this.session(message.session_id);
        }
        return;
      case "rate_limit_event":
        this.limit = readLimit(message.rate_limit_info);
        return;
      case "stream_event":
        return this.streamEvent(message.event);
      case "assistant":
        return this.contentBlocks(message.message, (block) => this.assistantBlock(block, typeof message.parent_tool_use_id === "string"));
      case "user":
        return this.contentBlocks(message.message, (block) => this.toolResult(block));
      case "result":
        return this.finalResult(message);
    }
  }

  private emit(event: TurnEvent): void {
    this.io.emit(event);
  }

  private session(id: unknown): void {
    if (typeof id !== "string" || !id || id === this.sessionId) return;
    this.sessionId = id;
    this.emit({ type: "session", id });
  }

  private text(text: string): void {
    if (!text) return;
    const gap = this.newMessage && this.collected && !/\s$/.test(this.collected) ? "\n\n" : "";
    this.newMessage = false;
    this.collected += gap + text;
    this.emit({ type: "text", text: gap + text });
  }

  private streamEvent(event: unknown): void {
    if (!isRecord(event)) return;
    if (event.type === "message_start") this.newMessage = true;
    if (event.type !== "content_block_delta" || !isRecord(event.delta) || event.delta.type !== "text_delta") return;
    const text = asString(event.delta.text);
    if (text === undefined) return;
    this.streamed = true;
    this.text(text);
  }

  private contentBlocks(message: unknown, each: (block: Record<string, unknown>) => void): void {
    if (!isRecord(message) || !Array.isArray(message.content)) return;
    for (const block of message.content) if (isRecord(block)) each(block);
  }

  private assistantBlock(block: Record<string, unknown>, fromSubagent: boolean): void {
    if (block.type === "text") {
      // With --include-partial-messages the text came as deltas already.
      if (!this.streamed) {
        this.newMessage = true;
        this.text(asString(block.text) ?? "");
      }
      return;
    }
    if (block.type !== "tool_use") return;
    const id = asString(block.id);
    const name = asString(block.name);
    if (!id || !name) return;
    this.open.add(id);
    this.newMessage = true;
    if (name === TODO_TOOL || name === TOOL_SEARCH || name.startsWith(`mcp__${TOOLS_SERVER}__`)) {
      this.quiet.add(id);
      // A sub-agent's list is about its part of the work, not the bot's plan.
      if (name === TODO_TOOL && !fromSubagent) this.emit({ type: "plan", steps: readTodos(block.input) });
      return;
    }
    const tool = describeClaudeTool(name, isRecord(block.input) ? block.input : {});
    this.steps.set(id, { title: tool.stepTitle, kind: tool.kind });
    this.emit({ type: "step", id: cut(id, 120), title: tool.stepTitle, kind: tool.kind, status: "running" });
  }

  private toolResult(block: Record<string, unknown>): void {
    if (block.type !== "tool_result") return;
    const id = asString(block.tool_use_id);
    if (id) this.open.delete(id);
    if (!id || this.quiet.has(id)) return;
    const step = this.steps.get(id) ?? { title: "Tool", kind: "other" as StepKind };
    const detail = toolResultText(block.content);
    this.emit({ type: "step", id: cut(id, 120), title: step.title, kind: step.kind, status: block.is_error === true ? "failed" : "succeeded", ...(detail ? { detail: cut(detail, 2000) } : {}) });
  }

  private finalResult(message: Record<string, unknown>): void {
    this.session(message.session_id);
    const isError = message.is_error === true;
    this.result = { isError, text: asString(message.result) ?? (isError ? asString(message.subtype) ?? "" : "") };
    const used = readUsage(message.usage);
    // It answers again when work it left running ends, and each answer comes with its own part of the usage.
    if (used) this.usage = { inputTokens: (this.usage?.inputTokens ?? 0) + used.inputTokens, outputTokens: (this.usage?.outputTokens ?? 0) + used.outputTokens };
  }
}

/** The whole prompt counts, as everywhere in BotDesk: Anthropic counts what came from or went to its cache apart. */
function readUsage(usage: unknown): Usage | null {
  if (!isRecord(usage) || typeof usage.input_tokens !== "number" || typeof usage.output_tokens !== "number") return null;
  const cached = [usage.cache_creation_input_tokens, usage.cache_read_input_tokens].filter((tokens) => typeof tokens === "number");
  return { inputTokens: cached.reduce((sum, tokens) => sum + tokens, usage.input_tokens), outputTokens: usage.output_tokens };
}

function toolResultText(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .map((part) => (isRecord(part) && part.type === "text" ? (asString(part.text) ?? "") : ""))
    .filter(Boolean)
    .join("\n");
}
