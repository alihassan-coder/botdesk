// A stand-in for Codex (`codex`): `--version`, `login status`, and `app-server` speaking JSONL
// with no "jsonrpc" field, with the method and field names of codex-cli 0.159.2 (from
// `codex app-server generate-ts`). Driven by FAKE_CODEX_LOGIN (in | out), FAKE_CODEX_ACCOUNT
// (chatgpt | apiKey), FAKE_SCENARIO (text | question | helper | approve | withdraw | tools | plan | limit | fail | hang |
// ignore-interrupt), FAKE_CODEX_WEB (disabled | cached | indexed | live | unset), FAKE_TOOL_CALLS (see mcp-client.js) and
// FAKE_RECORD.
"use strict";
const fs = require("node:fs");
const { useBotTools } = require("./mcp-client.js");

const args = process.argv.slice(2);
const env = process.env;
const record = (data) => env.FAKE_RECORD && fs.appendFileSync(env.FAKE_RECORD, `${JSON.stringify(data)}\n`);
// FAKE_BURST=1: everything sent in one moment goes out in one write, as a busy machine can deliver it
// (a turn's start, its first words and its token usage together).
let burst = null;
const send = (message) => {
  const line = `${JSON.stringify(message)}\n`;
  if (process.env.FAKE_BURST !== "1") return void process.stdout.write(line);
  if (burst === null) {
    burst = "";
    setImmediate(() => {
      process.stdout.write(burst);
      burst = null;
    });
  }
  burst += line;
};
const notify = (method, params) => send({ method, params });

if (args[0] === "--version") {
  process.stdout.write("codex-cli 0.159.2\n");
  process.exit(0);
}
if (args[0] === "login" && args[1] === "status") {
  if (env.FAKE_CODEX_LOGIN === "out") {
    process.stderr.write("Not logged in\n");
    process.exit(1);
  }
  process.stderr.write("Logged in using ChatGPT\n");
  process.exit(0);
}
if (args[0] !== "app-server") {
  process.stderr.write(`fake-codex: unexpected ${args.join(" ")}\n`);
  process.exit(64);
}

let nextId = 100;
const waiting = new Map();
/** A request from the "server" (codex) to the client (BotDesk). */
function ask(method, params) {
  const id = nextId++;
  send({ id, method, params });
  return new Promise((resolve) => waiting.set(id, resolve));
}

const THREAD = "0193f1c2-7c55-7d61-a1f0-9c6c1f0b2a11";
const TURN = "turn-1";
let threadId = THREAD;
let onInterrupt = null;
/** What the thread's earlier turns used: its total goes on from there. */
let usedBefore = 0;
/** One request's tokens. */
function used(where, input, output) {
  const count = (inputTokens, outputTokens) => ({ totalTokens: inputTokens + outputTokens, inputTokens, cachedInputTokens: 0, cacheWriteInputTokens: 0, outputTokens, reasoningOutputTokens: 0 });
  notify("thread/tokenUsage/updated", { threadId, turnId: TURN, ...where, tokenUsage: { total: count(usedBefore + input, usedBefore + output), last: count(input, output), modelContextWindow: null } });
}
/** The thread's own config, as thread/start or thread/resume gave it. */
let threadConfig = {};

const models = [
  { id: "gpt-6.1-terra", model: "gpt-6.1-terra", displayName: "GPT-6.1 Terra", description: "", hidden: false, isDefault: true },
  { id: "gpt-old", model: "gpt-old", displayName: "Old", description: "", hidden: true, isDefault: false },
  { id: "gpt-6.1-sol", model: "gpt-6.1-sol", displayName: "GPT-6.1 Sol", description: "", hidden: false, isDefault: false },
];

async function runTurn() {
  const scenario = env.FAKE_SCENARIO || "text";
  const item = (type, fields) => ({ type, id: fields.id, ...fields });
  const message = (id, text) => {
    notify("item/started", { threadId, turnId: TURN, startedAtMs: Date.now(), item: item("agentMessage", { id, text: "" }) });
    for (const piece of text.match(/.{1,6}/g)) notify("item/agentMessage/delta", { threadId, turnId: TURN, itemId: id, delta: piece });
    notify("item/completed", { threadId, turnId: TURN, completedAtMs: Date.now(), item: item("agentMessage", { id, text }) });
  };
  const done = (status, error = null) => notify("turn/completed", { threadId, turn: { id: TURN, items: [], status, error, startedAt: null, completedAt: null, durationMs: null } });

  if (scenario === "text") {
    message("msg-1", "Hello from Codex");
    used({}, 20, 10);
    return done("completed");
  }
  if (scenario === "question") {
    // Its newer models can ask the person something and go on: a whole message, with no deltas.
    const question = { id: "call-1", text: "Which day is lunch?\n- Friday\n- Monday", phase: "final_answer", delivery: "async", questions: [{ title: "Which day is lunch?", options: ["Friday", "Monday"] }] };
    for (const phase of ["started", "completed"]) notify(`item/${phase}`, { threadId, turnId: TURN, startedAtMs: Date.now(), item: item("agentMessage", question) });
    message("msg-1", "I'll go on when I know.");
    return done("completed");
  }
  if (scenario === "helper") {
    // A helper works on a thread of its own, and Codex reports it here as well, in between the bot's own words.
    const helper = { threadId: "thr-helper", turnId: "turn-helper" };
    const says = (where, id, delta) => notify("item/agentMessage/delta", { threadId, turnId: TURN, ...where, itemId: id, delta });
    says({}, "msg-1", "There are ");
    says(helper, "msg-h", "HELPER: ");
    const command = { id: "item-h", command: "wc -l spoons", cwd: process.cwd(), status: "inProgress", commandActions: [], aggregatedOutput: null, exitCode: null };
    notify("item/started", { ...helper, startedAtMs: Date.now(), item: item("commandExecution", command) });
    await ask("item/commandExecution/requestApproval", { kind: "command", ...helper, itemId: "item-h", startedAtMs: Date.now(), environmentId: null, command: "wc -l spoons", cwd: process.cwd(), reason: null });
    notify("item/completed", { ...helper, completedAtMs: Date.now(), item: item("commandExecution", { ...command, status: "completed", aggregatedOutput: "3", exitCode: 0 }) });
    notify("turn/plan/updated", { ...helper, explanation: null, plan: [{ step: "Count", status: "completed" }] });
    says(helper, "msg-h", "three.");
    used(helper, 5, 1);
    notify("error", { ...helper, error: { message: "The helper stopped", codexErrorInfo: "usageLimitExceeded", additionalDetails: null, misalignment: null }, willRetry: false });
    says({}, "msg-1", "three spoons.");
    notify("item/completed", { threadId, turnId: TURN, completedAtMs: Date.now(), item: item("agentMessage", { id: "msg-1", text: "There are three spoons." }) });
    notify("item/completed", { ...helper, completedAtMs: Date.now(), item: item("agentMessage", { id: "msg-h", text: "HELPER: three." }) });
    used({}, 20, 10);
    return done("completed");
  }
  if (scenario === "approve") {
    const command = { id: "item-cmd", command: "npm test", cwd: process.cwd(), status: "inProgress", commandActions: [], aggregatedOutput: null, exitCode: null };
    notify("item/started", { threadId, turnId: TURN, startedAtMs: Date.now(), item: item("commandExecution", command) });
    const run = await ask("item/commandExecution/requestApproval", { kind: "command", threadId, turnId: TURN, itemId: "item-cmd", startedAtMs: Date.now(), environmentId: null, command: "npm test", cwd: process.cwd(), reason: null });
    record({ answered: "item/commandExecution/requestApproval", result: run });
    const ran = run.decision === "accept";
    notify("item/completed", { threadId, turnId: TURN, completedAtMs: Date.now(), item: item("commandExecution", { ...command, status: ran ? "completed" : "declined", aggregatedOutput: ran ? "3 passed" : null, exitCode: ran ? 0 : null }) });

    const patch = { id: "item-patch", changes: [{ path: "src/a.ts", kind: { type: "update", move_path: null }, diff: "" }], status: "inProgress" };
    notify("item/started", { threadId, turnId: TURN, startedAtMs: Date.now(), item: item("fileChange", patch) });
    const edit = await ask("item/fileChange/requestApproval", { threadId, turnId: TURN, itemId: "item-patch", startedAtMs: Date.now(), reason: "Fix the bug" });
    record({ answered: "item/fileChange/requestApproval", result: edit });
    notify("item/completed", { threadId, turnId: TURN, completedAtMs: Date.now(), item: item("fileChange", { ...patch, status: edit.decision === "accept" ? "completed" : "declined" }) });
    message("msg-2", ran ? "Tests pass." : "I couldn't run the tests.");
    return done("completed");
  }
  if (scenario === "withdraw") {
    // Codex asks, then settles the question itself before BotDesk answers.
    const id = nextId;
    const pending = ask("item/commandExecution/requestApproval", { kind: "command", threadId, turnId: TURN, itemId: "item-cmd", startedAtMs: Date.now(), environmentId: null, command: "npm test", cwd: process.cwd(), reason: null });
    setTimeout(() => notify("serverRequest/resolved", { threadId, requestId: id }), 200);
    record({ answered: "item/commandExecution/requestApproval", result: await pending });
    message("msg-1", "Moved on.");
    return done("completed");
  }
  if (scenario === "tools") {
    const server = threadConfig["mcp_servers.botdesk_tools"];
    let calls = 0;
    const text = await useBotTools(server.url, "fake-codex", record, (tool, args) => {
      const call = { id: `item-bot-${++calls}`, server: "botdesk_tools", tool, arguments: args };
      notify("item/started", { threadId, turnId: TURN, startedAtMs: Date.now(), item: item("mcpToolCall", { ...call, status: "inProgress" }) });
      return (_answer, ok) => notify("item/completed", { threadId, turnId: TURN, completedAtMs: Date.now(), item: item("mcpToolCall", { ...call, status: ok ? "completed" : "failed" }) });
    });
    message("msg-1", text);
    return done("completed");
  }
  if (scenario === "plan") {
    const plan = (first, second) => notify("turn/plan/updated", { threadId, turnId: TURN, explanation: null, plan: [{ step: "Read the failing test", status: first }, { step: "Fix the bug", status: second }] });
    plan("inProgress", "pending");
    plan("completed", "inProgress");
    message("msg-1", "Fixed.");
    return done("completed");
  }
  if (scenario === "limit") {
    const error = { message: "You've hit your usage limit.", codexErrorInfo: "usageLimitExceeded", additionalDetails: null, misalignment: null };
    notify("error", { error, willRetry: false, threadId, turnId: TURN });
    return done("failed", error);
  }
  if (scenario === "fail") {
    notify("error", { error: { message: "The model is overloaded", codexErrorInfo: null, additionalDetails: null, misalignment: null }, willRetry: false, threadId, turnId: TURN });
    return done("failed", { message: "The model is overloaded", codexErrorInfo: null, additionalDetails: null, misalignment: null });
  }
  if (scenario === "hang" || scenario === "ignore-interrupt") {
    notify("item/started", { threadId, turnId: TURN, startedAtMs: Date.now(), item: item("agentMessage", { id: "msg-1", text: "" }) });
    notify("item/agentMessage/delta", { threadId, turnId: TURN, itemId: "msg-1", delta: "Thinking" });
    if (scenario === "hang") onInterrupt = () => done("interrupted");
  }
}

function handle(message) {
  record({ received: message });
  if (message.method === undefined) {
    const resolve = waiting.get(message.id);
    waiting.delete(message.id);
    return resolve?.(message.result ?? { error: message.error });
  }
  const { id, method, params } = message;
  const reply = (result) => send({ id, result });
  if (id === undefined) return; // a notification ("initialized")
  switch (method) {
    case "initialize":
      reply({ userAgent: "codex_cli_rs/0.159.2", codexHome: "/home/x/.codex", platformFamily: "unix", platformOs: "linux" });
      return notify("account/updated", { authMode: "chatgpt", planType: "plus" });
    case "account/read":
      return reply(env.FAKE_CODEX_ACCOUNT === "apiKey" ? { account: { type: "apiKey" }, requiresOpenaiAuth: true } : { account: { type: "chatgpt", email: null, planType: "plus" }, requiresOpenaiAuth: true });
    case "account/rateLimits/read": {
      if (env.FAKE_CODEX_USAGE === "unknown") return send({ id, error: { code: -32603, message: "Couldn't read the usage" } });
      const weekly = { usedPercent: env.FAKE_CODEX_USAGE === "weekly" ? 100 : 40, windowDurationMins: 10080, resetsAt: 1798200000 };
      const snapshot = { limitId: "codex", primary: { usedPercent: 100, windowDurationMins: 300, resetsAt: 1797948000 }, secondary: weekly };
      return reply({ rateLimits: snapshot, rateLimitsByLimitId: { codex: snapshot } });
    }
    case "model/list":
      return params.cursor === "page-2" ? reply({ data: models.slice(2), nextCursor: null }) : reply({ data: models.slice(0, 2), nextCursor: "page-2" });
    case "thread/start":
      threadConfig = params.config ?? {};
      return reply({ thread: { id: THREAD, sessionId: THREAD, turns: [] }, model: params.model || "gpt-6.1-terra", cwd: params.cwd });
    case "thread/resume":
      if (params.threadId === "gone") return send({ id, error: { code: -32600, message: `no rollout found for thread id ${params.threadId}` } });
      threadId = params.threadId;
      threadConfig = params.config ?? {};
      reply({ thread: { id: params.threadId, sessionId: params.threadId, turns: [] }, model: "gpt-6.1-terra", cwd: params.cwd });
      used({ turnId: "turn-0" }, 40, 4); // it says again where the last turn ended
      return void (usedBefore = 40);
    case "turn/start":
      reply({ turn: { id: TURN, items: [], status: "inProgress", error: null } });
      return void runTurn();
    case "turn/interrupt":
      if (env.FAKE_SCENARIO === "ignore-interrupt") return;
      reply({});
      return onInterrupt?.();
    case "config/read": // FAKE_CODEX_WEB: how the person set its web search; without it, a Codex that can't say
      if (!env.FAKE_CODEX_WEB) return send({ id, error: { code: -32601, message: `unknown method ${method}` } });
      return reply({ config: { model: null, web_search: env.FAKE_CODEX_WEB === "unset" ? null : env.FAKE_CODEX_WEB }, origins: {}, layers: null });
    default:
      return send({ id, error: { code: -32601, message: `unknown method ${method}` } });
  }
}

let buffer = "";
process.stdin.setEncoding("utf8").on("data", (chunk) => {
  buffer += chunk;
  let index;
  while ((index = buffer.indexOf("\n")) >= 0) {
    const line = buffer.slice(0, index).trim();
    buffer = buffer.slice(index + 1);
    if (line) handle(JSON.parse(line));
  }
});
process.stdin.on("end", () => process.exit(0));
