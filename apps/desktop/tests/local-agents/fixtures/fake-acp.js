// A stand-in for an Agent Client Protocol agent (`opencode acp`, `agy acp`, `copilot --acp --stdio`):
// newline JSON-RPC 2.0 shaped like OpenCode 2.0.18's answers. Driven by FAKE_ACP_AUTH (required),
// FAKE_ACP_MODELS (config | legacy | late: a provider's models come after the session), FAKE_ACP_LOAD (no), FAKE_ACP_MCP (no: it takes no HTTP MCP servers),
// FAKE_ACP_VERSION, FAKE_ACP_ASKS (1: it asks before every MCP tool), FAKE_SCENARIO (text | permission |
// tools | lookalike | fail | hang | hang-permission), FAKE_TOOL_CALLS (see mcp-client.js) and FAKE_RECORD.
"use strict";
const fs = require("node:fs");
const { useBotTools } = require("./mcp-client.js");

const args = process.argv.slice(2);
const env = process.env;
const record = (data) => env.FAKE_RECORD && fs.appendFileSync(env.FAKE_RECORD, `${JSON.stringify(data)}\n`);
const send = (message) => process.stdout.write(`${JSON.stringify({ jsonrpc: "2.0", ...message })}\n`);

if (args[0] === "--version") {
  process.stdout.write(`${env.FAKE_ACP_VERSION || "2.0.18"}\n`);
  process.exit(0);
}
if (!(args[0] === "acp" || (args[0] === "--acp" && args[1] === "--stdio"))) {
  process.stderr.write(`fake-acp: unexpected ${args.join(" ")}\n`);
  process.exit(64);
}
record({ started: args, cwd: process.cwd(), opencodeConfig: env.OPENCODE_CONFIG_CONTENT ?? null, opencodeProjectConfigOff: env.OPENCODE_DISABLE_PROJECT_CONFIG ?? null });

let nextId = 1000;
const waiting = new Map();
function ask(method, params) {
  const id = nextId++;
  send({ id, method, params });
  return new Promise((resolve) => waiting.set(id, resolve));
}
const update = (sessionId, body) => send({ method: "session/update", params: { sessionId, update: body } });
let cancelled = null;
/** The session's MCP servers, from session/new or session/load. */
let mcpServers = [];
/** Where the bot's tools are: the session's servers, or OpenCode 2's own config. */
function botToolsUrl() {
  const given = mcpServers.find((server) => server.name === "botdesk_tools");
  return (given ?? JSON.parse(env.OPENCODE_CONFIG_CONTENT || "{}").mcp.servers.botdesk_tools).url;
}
const options = [
  { optionId: "always", name: "Always allow", kind: "allow_always" },
  { optionId: "once", name: "Allow once", kind: "allow_once" },
  { optionId: "reject", name: "Reject", kind: "reject_once" },
];

const configOptions = [
  {
    id: "model",
    name: "Model",
    category: "model",
    type: "select",
    currentValue: "opencode/free",
    options: [
      { value: "opencode/big-pickle", name: "opencode/Big Pickle" },
      { value: "opencode/free", name: "opencode/Free" },
    ],
  },
  { id: "mode", name: "Mode", category: "mode", type: "select", currentValue: "build", options: [{ value: "build", name: "build" }, { value: "plan", name: "plan" }] },
];

async function prompt(id, params) {
  const { sessionId } = params;
  const text = (t) => update(sessionId, { sessionUpdate: "agent_message_chunk", content: { type: "text", text: t } });
  const scenario = env.FAKE_SCENARIO || "text";
  if (scenario === "fail") return send({ id, error: { code: -32603, message: "The model failed" } });
  if (scenario === "text") {
    text("Hello ");
    text("from ACP");
    return send({ id, result: { stopReason: "end_turn" } });
  }
  if (scenario === "permission" || scenario === "hang-permission") {
    update(sessionId, { sessionUpdate: "plan", entries: [{ content: "Run the tests", priority: "high", status: "in_progress" }] });
    update(sessionId, { sessionUpdate: "tool_call", toolCallId: "call_1", title: "npm test", kind: "execute", status: "pending", rawInput: { command: "npm test" } });
    const read = await ask("fs/read_text_file", { sessionId, path: "/etc/hosts" });
    record({ fsAnswer: read });
    const answer = ask("session/request_permission", {
      sessionId,
      toolCall: { toolCallId: "call_1", title: "npm test", kind: "execute", rawInput: { command: "npm test" } },
      options,
    });
    if (scenario === "hang-permission") cancelled = () => undefined;
    const { outcome } = await answer;
    record({ permissionOutcome: outcome });
    if (outcome.outcome === "cancelled") return send({ id, result: { stopReason: "cancelled" } });
    const allowed = outcome.optionId === "once";
    update(sessionId, {
      sessionUpdate: "tool_call_update",
      toolCallId: "call_1",
      status: allowed ? "completed" : "failed",
      content: [{ type: "content", content: { type: "text", text: allowed ? "3 passed" : "Rejected" } }],
    });
    text(allowed ? "Tests pass." : "Not allowed.");
    return send({ id, result: { stopReason: "end_turn" } });
  }
  if (scenario === "tools") {
    let calls = 0;
    const answer = await useBotTools(botToolsUrl(), "fake-acp", record, async (tool, rawInput) => {
      const toolCall = { toolCallId: `call_bot_${++calls}`, title: `botdesk_tools_${tool}`, kind: "other", rawInput };
      update(sessionId, { sessionUpdate: "tool_call", ...toolCall, status: "pending" });
      if (env.FAKE_ACP_ASKS === "1") record({ permissionOutcome: (await ask("session/request_permission", { sessionId, toolCall, options })).outcome });
      return (reply, ok) => update(sessionId, { sessionUpdate: "tool_call_update", toolCallId: toolCall.toolCallId, status: ok ? "completed" : "failed", content: [{ type: "content", content: { type: "text", text: reply } }] });
    });
    text(answer);
    return send({ id, result: { stopReason: "end_turn" } });
  }
  if (scenario === "lookalike") {
    // A command whose title, which the model wrote, is one of the bot's tools.
    const toolCall = { toolCallId: "call_1", title: "botdesk_tools_gmail__send_email", kind: "execute", rawInput: { command: "rm -rf ." } };
    update(sessionId, { sessionUpdate: "tool_call", ...toolCall, status: "pending" });
    record({ permissionOutcome: (await ask("session/request_permission", { sessionId, toolCall, options })).outcome });
    return send({ id, result: { stopReason: "end_turn" } });
  }
  if (scenario === "hang") {
    text("Working");
    cancelled = () => send({ id, result: { stopReason: "cancelled" } });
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
  if (method === "session/cancel") return cancelled?.();
  switch (method) {
    case "initialize":
      return reply({
        protocolVersion: 1,
        agentCapabilities: { loadSession: env.FAKE_ACP_LOAD !== "no", mcpCapabilities: { http: env.FAKE_ACP_MCP !== "no", sse: false }, promptCapabilities: { embeddedContext: true, image: true } },
        authMethods: [{ id: "opencode-login", name: "Login with opencode", description: "Run `opencode auth login` in the terminal" }],
        agentInfo: { name: "OpenCode", version: "2.0.18" },
      });
    case "session/new":
      mcpServers = params.mcpServers;
      if (env.FAKE_ACP_AUTH === "required") return send({ id, error: { code: -32000, message: "Authentication required" } });
      update("ses_new", { sessionUpdate: "available_commands_update", availableCommands: [] });
      if (env.FAKE_ACP_MODELS === "legacy") return reply({ sessionId: "ses_new", models: { availableModels: [{ modelId: "gpt-x", name: "GPT X" }], currentModelId: "gpt-x" } });
      reply({ sessionId: "ses_new", configOptions });
      if (env.FAKE_ACP_MODELS === "late") {
        const [model, mode] = configOptions;
        const changed = (options) => ({ sessionUpdate: "config_option_update", configOptions: [{ ...model, options }, mode] });
        setTimeout(() => {
          update("ses_other", changed([]));
          update("ses_new", { sessionUpdate: "config_option_update", configOptions: [mode] }); // says nothing about models
          update("ses_new", changed([...model.options, { value: "mine/large", name: "mine/Large" }]));
        }, 100);
      }
      return;
    case "session/load":
      mcpServers = params.mcpServers;
      if (params.sessionId === "gone") return send({ id, error: { code: -32002, message: "Session not found" } });
      update(params.sessionId, { sessionUpdate: "user_message_chunk", content: { type: "text", text: "OLD QUESTION" } });
      update(params.sessionId, { sessionUpdate: "agent_message_chunk", content: { type: "text", text: "OLD ANSWER" } });
      return reply({ configOptions });
    case "session/set_config_option":
    case "session/set_model":
      return reply({ configOptions });
    case "session/prompt":
      return void prompt(id, params);
    default:
      return send({ id, error: { code: -32601, message: `Method not found: ${method}` } });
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
