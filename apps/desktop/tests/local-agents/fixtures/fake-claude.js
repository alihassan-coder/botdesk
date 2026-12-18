// A stand-in for Claude Code (`claude`): `--version`, `auth status`, and `-p` with stream-json
// output that asks BotDesk's permission MCP tool before running a tool. Driven by environment
// variables: FAKE_CLAUDE_AUTH (plan | api_key | out | garbage | hang), FAKE_SCENARIO (text | tool |
// fail | crash | hang), FAKE_RESUME (missing), FAKE_RECORD (a file to append what it received to).
"use strict";
const fs = require("node:fs");

const args = process.argv.slice(2);
const env = process.env;
const out = (message) => process.stdout.write(`${JSON.stringify(message)}\n`);
const record = (data) => env.FAKE_RECORD && fs.appendFileSync(env.FAKE_RECORD, `${JSON.stringify(data)}\n`);
const hang = () => setInterval(() => undefined, 1000);
const flag = (name) => {
  const index = args.indexOf(name);
  return index >= 0 ? args[index + 1] : undefined;
};

function authStatus() {
  const state = env.FAKE_CLAUDE_AUTH || "plan";
  if (state === "hang") return hang();
  if (state === "garbage") {
    process.stdout.write("this is not json\n");
    return process.exit(0);
  }
  const answer = {
    plan: { loggedIn: true, authMethod: "claude.ai", apiProvider: "firstParty" },
    api_key: { loggedIn: true, authMethod: "api_key", apiProvider: "firstParty" },
    out: { loggedIn: false, authMethod: "none", apiProvider: "firstParty" },
  }[state];
  process.stdout.write(`${JSON.stringify(answer, null, 2)}\n`);
  process.exit(answer.loggedIn ? 0 : 1);
}

/** Calls BotDesk's permission tool the way an MCP client would, over Streamable HTTP. */
async function askPermission(url, toolName, input, toolUseId) {
  let sessionId;
  const post = async (message) => {
    const response = await fetch(url, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json, text/event-stream", ...(sessionId ? { "mcp-session-id": sessionId } : {}) },
      body: JSON.stringify(message),
    });
    sessionId = response.headers.get("mcp-session-id") || sessionId;
    if (response.status === 202) return null;
    const text = await response.text();
    if ((response.headers.get("content-type") || "").includes("text/event-stream")) {
      const data = text
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trim());
      return JSON.parse(data.at(-1));
    }
    return JSON.parse(text);
  };
  const init = await post({ jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "fake-claude", version: "1" } } });
  await post({ jsonrpc: "2.0", method: "notifications/initialized" });
  const list = await post({ jsonrpc: "2.0", id: 2, method: "tools/list", params: {} });
  record({ mcp: { init: init.result, tools: list.result.tools.map((t) => t.name) } });
  const call = await post({ jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "permission", arguments: { tool_name: toolName, input, tool_use_id: toolUseId } } });
  return JSON.parse(call.result.content[0].text);
}

async function turn() {
  let prompt = "";
  for await (const chunk of process.stdin) prompt += chunk;
  const mcpConfig = JSON.parse(fs.readFileSync(flag("--mcp-config"), "utf8"));
  record({ args, cwd: process.cwd(), prompt, system: fs.readFileSync(flag("--append-system-prompt-file"), "utf8"), mcpConfig, mcpToolTimeout: env.MCP_TOOL_TIMEOUT });

  if (flag("--resume") && env.FAKE_RESUME === "missing") {
    process.stderr.write(`No conversation found with session ID: ${flag("--resume")}\n`);
    return process.exit(1);
  }
  const session = flag("--resume") || "sess-1";
  out({ type: "system", subtype: "init", session_id: session, model: flag("--model") || "default", permissionMode: flag("--permission-mode") });
  const delta = (text) => out({ type: "stream_event", session_id: session, event: { type: "content_block_delta", index: 0, delta: { type: "text_delta", text } } });
  const result = (fields) => out({ type: "result", subtype: "success", is_error: false, session_id: session, usage: { input_tokens: 12, output_tokens: 5 }, total_cost_usd: 0.01, ...fields });

  const scenario = env.FAKE_SCENARIO || "text";
  if (scenario === "text") {
    delta("Hello ");
    delta("world");
    out({ type: "assistant", message: { content: [{ type: "text", text: "Hello world" }] } });
    result({ result: "Hello world" });
    return process.exit(0);
  }
  if (scenario === "tool") {
    const input = { command: "npm test", description: "Run the tests" };
    out({ type: "assistant", message: { content: [{ type: "tool_use", id: "toolu_1", name: "Bash", input }] } });
    const decision = await askPermission(mcpConfig.mcpServers.botdesk.url, "Bash", input, "toolu_1");
    record({ decision });
    if (decision.behavior === "allow") {
      out({ type: "user", message: { content: [{ type: "tool_result", tool_use_id: "toolu_1", content: [{ type: "text", text: "3 passed" }], is_error: false }] } });
      delta("Tests pass.");
      result({ result: "Tests pass." });
    } else {
      out({ type: "user", message: { content: [{ type: "tool_result", tool_use_id: "toolu_1", content: decision.message, is_error: true }] } });
      delta("I wasn't allowed to run the tests.");
      result({ result: "I wasn't allowed to run the tests." });
    }
    return process.exit(0);
  }
  if (scenario === "fail") {
    out({ type: "result", subtype: "error_during_execution", is_error: true, session_id: session, result: "Something broke" });
    return process.exit(1);
  }
  if (scenario === "crash") {
    process.stderr.write("TypeError: boom\n    at somewhere\nError: the model is unavailable\n");
    return process.exit(2);
  }
  if (scenario === "hang") {
    delta("Working");
    return hang();
  }
}

if (args[0] === "--version") {
  process.stdout.write("2.1.347 (Claude Code)\n");
} else if (args[0] === "auth" && args[1] === "status") {
  authStatus();
} else if (args[0] === "-p") {
  turn().catch((error) => {
    process.stderr.write(`${error.stack}\n`);
    process.exit(3);
  });
} else {
  process.stderr.write(`fake-claude: unexpected ${args.join(" ")}\n`);
  process.exit(64);
}
