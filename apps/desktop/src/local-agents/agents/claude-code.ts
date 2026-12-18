/*
 * Claude Code, driven as `claude -p` with stream-json output (ADR 0033 §6). Its permission prompts
 * go to a local MCP tool (permission-mcp.ts), which asks BotDesk's server. The prompt goes in on
 * stdin and the bot's instructions in a temp file: neither is ever on the command line.
 */
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { clampTurnSeconds } from "../checks";
import { readLines } from "../process/lines";
import { startPermissionServer, type PermissionResult } from "../permission-mcp";
import type { AgentModel, StepKind, TurnEvent, Usage } from "../types";
import {
  agentResult,
  asString,
  cut,
  DETECT_TIMEOUTS,
  errorMessage,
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

export function createClaudeCodeAdapter({ timeouts = DETECT_TIMEOUTS }: { timeouts?: DetectTimeouts } = {}): AgentAdapter {
  return {
    id: BASE.id,
    name: BASE.name,
    detect: (env) => detect(env, timeouts).catch((error) => agentResult(BASE, { status: "error", detail: `The check failed: ${errorMessage(error)}` })),
    runTurn,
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

/* ---------- A turn ---------- */

async function runTurn({ turn, folder, env }: TurnInput, io: TurnIO): Promise<TurnResult> {
  const exe = await env.findExecutable(PROGRAMS);
  if (!exe) return { status: "failed", reply: "", error: "Claude Code isn't installed on this computer any more." };
  return withTempFolder(env.tmpDir, async (temp) => {
    let asked = 0;
    const permissions = await startPermissionServer(async (request, withdrawn): Promise<PermissionResult> => {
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
    try {
      const mcpConfig = join(temp, "mcp.json");
      await writeFile(mcpConfig, JSON.stringify({ mcpServers: { botdesk: { type: "http", url: permissions.url } } }), "utf8");
      const args = ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages"];
      if (turn.model !== "default") args.push("--model", turn.model);
      args.push("--permission-mode", turn.securityLevel === "read-only" ? "plan" : "default");
      args.push("--permission-prompt-tool", "mcp__botdesk__permission", "--mcp-config", mcpConfig, "--strict-mcp-config");
      // No user, project or local settings files: their allow rules and hooks would act without asking BotDesk,
      // and the agent could write one into its own folder for its next turn. Sign-in isn't a setting: it still works.
      args.push("--setting-sources", "");
      if (turn.instructions.trim()) {
        const instructions = join(temp, "instructions.md");
        await writeFile(instructions, turn.instructions, "utf8");
        args.push("--append-system-prompt-file", instructions);
      }
      if (turn.resumeSessionId) args.push("--resume", turn.resumeSessionId);
      return await runClaude(env, exe, args, folder, turn, io);
    } finally {
      await permissions.close();
    }
  });
}

async function runClaude(env: AgentEnv, exe: string, args: string[], folder: string, turn: TurnInput["turn"], io: TurnIO): Promise<TurnResult> {
  const child = env.spawn({
    command: exe,
    args,
    cwd: folder,
    // A person may take a while to answer an Approval: the permission tool mustn't time out first.
    env: { ...env.env, MCP_TOOL_TIMEOUT: String(clampTurnSeconds(turn.maxSeconds) * 1000) },
  });
  const stream = new ClaudeStream(io);
  let stderr = "";
  child.stderr.setEncoding("utf8").on("data", (chunk: string) => {
    stderr = (stderr + chunk).slice(-4_000);
  });
  readLines(child.stdout, (line) => stream.line(line));
  child.stdin.end(turn.prompt);
  const stop = () => void child.stop();
  if (io.signal.aborted) stop();
  io.signal.addEventListener("abort", stop, { once: true });
  const exit = await child.exited;
  io.signal.removeEventListener("abort", stop);

  if (io.signal.aborted) return { status: "cancelled", reply: stream.reply(), sessionId: stream.sessionId };
  const result = stream.result;
  if (result && !result.isError) return { status: "succeeded", reply: stream.reply(), sessionId: stream.sessionId, ...(stream.usage ? { usage: stream.usage } : {}) };
  if (turn.resumeSessionId && !stream.started && /no conversation found|session.*not found/i.test(stderr)) {
    return { status: "failed", reply: "", error: "The Claude Code session to continue is gone.", resumeFailed: true };
  }
  const why = result?.text || lastLine(stderr) || (exit.error ? `It couldn't start: ${exit.error}` : `It stopped with exit code ${exit.code}.`);
  return { status: "failed", reply: stream.reply(), error: cut(`Claude Code: ${why}`, 2000), sessionId: stream.sessionId };
}

/** Reads Claude Code's stream-json output into turn events and a result. */
class ClaudeStream {
  sessionId: string | undefined;
  usage: Usage | undefined;
  result: { isError: boolean; text: string } | undefined;
  /** Claude Code said hello (system/init): it got past loading the session. */
  started = false;
  private streamed = false;
  private newMessage = false;
  private collected = "";
  private readonly steps = new Map<string, { title: string; kind: StepKind }>();

  constructor(private readonly io: TurnIO) {}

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
          this.sessionId = asString(message.session_id) ?? this.sessionId;
        }
        return;
      case "stream_event":
        return this.streamEvent(message.event);
      case "assistant":
        return this.contentBlocks(message.message, (block) => this.assistantBlock(block));
      case "user":
        return this.contentBlocks(message.message, (block) => this.toolResult(block));
      case "result":
        return this.finalResult(message);
    }
  }

  private emit(event: TurnEvent): void {
    this.io.emit(event);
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

  private assistantBlock(block: Record<string, unknown>): void {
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
    const tool = describeClaudeTool(name, isRecord(block.input) ? block.input : {});
    this.steps.set(id, { title: tool.stepTitle, kind: tool.kind });
    this.newMessage = true;
    this.emit({ type: "step", id: cut(id, 120), title: tool.stepTitle, kind: tool.kind, status: "running" });
  }

  private toolResult(block: Record<string, unknown>): void {
    if (block.type !== "tool_result") return;
    const id = asString(block.tool_use_id);
    if (!id) return;
    const step = this.steps.get(id) ?? { title: "Tool", kind: "other" as StepKind };
    const detail = toolResultText(block.content);
    this.emit({ type: "step", id: cut(id, 120), title: step.title, kind: step.kind, status: block.is_error === true ? "failed" : "succeeded", ...(detail ? { detail: cut(detail, 2000) } : {}) });
  }

  private finalResult(message: Record<string, unknown>): void {
    this.sessionId = asString(message.session_id) ?? this.sessionId;
    const isError = message.is_error === true;
    this.result = { isError, text: asString(message.result) ?? (isError ? asString(message.subtype) ?? "" : "") };
    const usage = message.usage;
    if (isRecord(usage) && typeof usage.input_tokens === "number" && typeof usage.output_tokens === "number") {
      this.usage = { inputTokens: usage.input_tokens, outputTokens: usage.output_tokens };
    }
  }
}

function toolResultText(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .map((part) => (isRecord(part) && part.type === "text" ? (asString(part.text) ?? "") : ""))
    .filter(Boolean)
    .join("\n");
}
