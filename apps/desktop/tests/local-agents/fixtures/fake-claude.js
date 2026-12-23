// A stand-in for Claude Code (`claude`): `--version`, `auth status`, and `-p` with stream-json
// output that asks BotDesk's permission MCP tool before running a tool. Driven by environment
// variables: FAKE_CLAUDE_AUTH (plan | api_key | out | garbage | hang), FAKE_SCENARIO (text | tool |
// tools | tool-search | todos | limit | credits | overage | fail | crash | hang | lingers | works-on), FAKE_TOOL_CALLS (see mcp-client.js), FAKE_RESUME (missing), FAKE_RECORD (a file to append what it received to).
"use strict";
const fs = require("node:fs");
const { connectMcp, useBotTools } = require("./mcp-client.js");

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
  const client = await connectMcp(url, "fake-claude");
  record({ mcp: { init: client.init, tools: (await client.tools()).map((t) => t.name) } });
  const answer = await client.call("permission", { tool_name: toolName, input, tool_use_id: toolUseId });
  return JSON.parse(answer.content[0].text);
}

async function turn() {
  let prompt = "";
  for await (const chunk of process.stdin) prompt += chunk;
  const mcpConfig = JSON.parse(fs.readFileSync(flag("--mcp-config"), "utf8"));
  record({ args, cwd: process.cwd(), prompt, system: fs.readFileSync(flag("--append-system-prompt-file"), "utf8"), mcpConfig, mcpToolTimeout: env.MCP_TOOL_TIMEOUT, mcpIdleTimeout: env.CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT, todoTools: env.CLAUDE_CODE_ENABLE_TODO_TOOLS, tasks: env.CLAUDE_CODE_ENABLE_TASKS, resumesByItself: env.CLAUDE_CODE_RESUME_INTERRUPTED_TURN ?? null, fileMentions: env.CLAUDE_CODE_DISABLE_FILE_MENTIONS === "1" ? "off" : "on" });

  if (flag("--resume") && env.FAKE_RESUME === "missing") {
    process.stderr.write(`No conversation found with session ID: ${flag("--resume")}\n`);
    return process.exit(1);
  }
  const session = flag("--resume") || "sess-1";
  out({ type: "system", subtype: "init", session_id: session, model: flag("--model") || "default", permissionMode: flag("--permission-mode") });
  const delta = (text) => out({ type: "stream_event", session_id: session, event: { type: "content_block_delta", index: 0, delta: { type: "text_delta", text } } });
  const result = (fields) => out({ type: "result", subtype: "success", is_error: false, session_id: session, usage: { input_tokens: 2, cache_creation_input_tokens: 3, cache_read_input_tokens: 7, output_tokens: 5 }, total_cost_usd: 0.01, ...fields });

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
  if (scenario === "tools") {
    delta("On it.");
    let calls = 0;
    const text = await useBotTools(mcpConfig.mcpServers.botdesk_tools.url, "fake-claude", record, (name, input) => {
      const id = `toolu_bot_${++calls}`;
      out({ type: "assistant", message: { content: [{ type: "tool_use", id, name: `mcp__botdesk_tools__${name}`, input }] } });
      return (answer, ok) => out({ type: "user", message: { content: [{ type: "tool_result", tool_use_id: id, content: [{ type: "text", text: answer }], is_error: !ok }] } });
    });
    delta(text);
    result({ result: text });
    return process.exit(0);
  }
  if (scenario === "tool-search") {
    // Its rarer tools (the web, the to-do list) are only names until it looks them up.
    out({ type: "assistant", message: { content: [{ type: "tool_use", id: "toolu_search", name: "ToolSearch", input: { query: "select:WebFetch", max_results: 5 } }] } });
    out({ type: "user", message: { content: [{ type: "tool_result", tool_use_id: "toolu_search", content: [{ type: "tool_reference", tool_name: "WebFetch" }] }] } });
    const input = { url: "https://example.com/hours", prompt: "When is it open?" };
    out({ type: "assistant", message: { content: [{ type: "tool_use", id: "toolu_fetch", name: "WebFetch", input }] } });
    await askPermission(mcpConfig.mcpServers.botdesk.url, "WebFetch", input, "toolu_fetch");
    out({ type: "user", message: { content: [{ type: "tool_result", tool_use_id: "toolu_fetch", content: "From seven." }] } });
    result({ result: "From seven." });
    return process.exit(0);
  }
  if (scenario === "todos") {
    const todos = (id, list, parent = null) => {
      out({ type: "assistant", parent_tool_use_id: parent, message: { content: [{ type: "tool_use", id, name: "TodoWrite", input: { todos: list } }] } });
      out({ type: "user", parent_tool_use_id: parent, message: { content: [{ type: "tool_result", tool_use_id: id, content: "Todos have been modified" }] } });
    };
    todos("toolu_1", [
      { content: "Read the failing test", status: "in_progress", activeForm: "Reading the failing test" },
      { content: "Fix the bug", status: "pending", activeForm: "Fixing the bug" },
    ]);
    todos("toolu_sub", [{ content: "A sub-agent's own list", status: "in_progress", activeForm: "x" }], "toolu_task");
    todos("toolu_2", [
      { content: "Read the failing test", status: "completed", activeForm: "Reading the failing test" },
      { content: "Fix the bug", status: "in_progress", activeForm: "Fixing the bug" },
    ]);
    result({ result: "Fixed." });
    return process.exit(0);
  }
  if (scenario === "limit" || scenario === "credits" || scenario === "overage") {
    delta("Halfway there.");
    const event = (rate_limit_info) => out({ type: "rate_limit_event", rate_limit_info, uuid: "u", session_id: session });
    event({ status: "allowed_warning", resetsAt: 1797948000, rateLimitType: "seven_day", utilization: 0.9 });
    event({ status: "rejected", resetsAt: 1797948000, rateLimitType: "five_hour", ...(scenario === "credits" ? { errorCode: "credits_required" } : {}), ...(scenario === "overage" ? { isUsingOverage: true } : {}) });
    result({ is_error: true, result: scenario === "credits" ? "Usage credits required" : scenario === "overage" ? "API Error: 500" : "You've hit your session limit · resets 7pm" });
    return process.exit(1);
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
  if (scenario === "lingers") {
    // It has answered, and something it started keeps it from ending.
    record({ pid: process.pid });
    delta("Fixed.");
    result({ result: "Fixed." });
    return hang();
  }
  if (scenario === "works-on") {
    // Its first answer comes while a sub-agent still works; the whole one follows.
    result({ result: "The sub-agent is on it." });
    for (let i = 0; i < 10; i++) {
      await new Promise((resolve) => setTimeout(resolve, 300));
      delta(".");
    }
    result({ result: "All of it is done." });
    return process.exit(0);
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
