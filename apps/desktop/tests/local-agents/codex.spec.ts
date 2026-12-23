import { expect, test } from "@playwright/test";
import { createCodexAdapter } from "../../src/local-agents/agents/codex";
import { botTools, fakeEnv, fakeIO, localTurn, QUICK, recorder, tempFolder } from "./helpers";

const codex = { codex: { path: "C:\\fake\\npm\\codex.cmd", fixture: "fake-codex.js" } };
const adapter = createCodexAdapter({ timeouts: QUICK });
const turn = (fields: Parameters<typeof localTurn>[0] = {}) => localTurn({ agent: "codex", ...fields });

test.describe("checking Codex", () => {
  test("signed in: ready, with the plan and the visible models from every page of model/list", async () => {
    expect(await adapter.detect(fakeEnv(codex))).toEqual({
      id: "codex",
      name: "Codex",
      version: "0.159.2",
      status: "ready",
      detail: "Signed in with ChatGPT (Plus)",
      signInCommand: "codex login",
      usesApiKey: false,
      models: [
        { id: "default", name: "Default" },
        { id: "gpt-6.1-terra", name: "GPT-6.1 Terra" },
        { id: "gpt-6.1-sol", name: "GPT-6.1 Sol" },
      ],
    });
  });

  test("an API key account, or OPENAI_API_KEY in the environment, is billed", async () => {
    expect(await adapter.detect(fakeEnv(codex, { FAKE_CODEX_ACCOUNT: "apiKey" }))).toMatchObject({ status: "ready", usesApiKey: true, detail: "Using an API key" });
    expect(await adapter.detect(fakeEnv(codex, { OPENAI_API_KEY: "test-openai-not-real-1234" }))).toMatchObject({ status: "ready", usesApiKey: true });
  });

  test("signed out", async () => {
    expect(await adapter.detect(fakeEnv(codex, { FAKE_CODEX_LOGIN: "out" }))).toMatchObject({ status: "signed_out", models: [], signInCommand: "codex login" });
  });

  test("not installed", async () => {
    expect(await adapter.detect(fakeEnv({}))).toMatchObject({ status: "not_installed" });
  });
});

test.describe("a Codex turn", () => {
  let folder: ReturnType<typeof tempFolder>;
  let record: ReturnType<typeof recorder>;
  test.beforeEach(() => {
    folder = tempFolder();
    record = recorder();
  });
  test.afterEach(() => {
    folder.remove();
    record.remove();
  });
  const received = (method: string) => record.lines().map((l) => l.received as { method?: string; params?: Record<string, unknown> } | undefined).find((m) => m?.method === method);

  test("starts a thread in the bot's folder, streams the reply, and ends with the thread id", async () => {
    const io = fakeIO();
    const result = await adapter.runTurn({ turn: turn({ model: "gpt-6.1-sol" }), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file }) }, io.io);

    expect(result).toEqual({ status: "succeeded", reply: "Hello from Codex", sessionId: "0193f1c2-7c55-7d61-a1f0-9c6c1f0b2a11", usage: { inputTokens: 20, outputTokens: 10 } });
    expect(io.text()).toBe("Hello from Codex");
    expect(received("initialize")?.params).toEqual({ clientInfo: { name: "botdesk", title: "BotDesk", version: "0.2.0" }, capabilities: null });
    expect(record.lines().some((l) => (l.received as { method?: string })?.method === "initialized")).toBe(true);
    expect(received("thread/start")?.params).toEqual({ cwd: folder.dir, approvalPolicy: "untrusted", approvalsReviewer: "user", sandbox: "workspace-write", model: "gpt-6.1-sol", developerInstructions: "You fix bugs.", config: expect.any(Object) });
    expect(received("turn/start")?.params).toEqual({ threadId: "0193f1c2-7c55-7d61-a1f0-9c6c1f0b2a11", input: [{ type: "text", text: turn().prompt, text_elements: [] }] });
    expect(record.lines().every((l) => !(l.received as { jsonrpc?: string })?.jsonrpc)).toBe(true);
  });

  test("read-only gets the read-only sandbox; default model is left out; a session continues with thread/resume", async () => {
    await adapter.runTurn({ turn: turn({ securityLevel: "read-only", resumeSessionId: "thr-old" }), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file }) }, fakeIO().io);
    const resume = received("thread/resume")?.params;
    expect(resume).toMatchObject({ threadId: "thr-old", sandbox: "read-only", approvalPolicy: "untrusted", approvalsReviewer: "user" });
    expect(resume).not.toHaveProperty("model");
    expect(received("thread/start")).toBeUndefined();
  });

  test("a continued thread gets today's instructions with the prompt: it keeps the ones it started with", async () => {
    await adapter.runTurn({ turn: turn({ resumeSessionId: "thr-old" }), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_RECORD: record.file }) }, fakeIO().io);
    const [{ text }] = received("turn/start")?.params?.input as { text: string }[];
    expect(text).toContain("You fix bugs.");
    expect(text.endsWith(turn().prompt)).toBe(true);
  });

  test("the bot's tools are an MCP server of this thread only, allowed at once, with no steps of their own", async () => {
    for (const resumeSessionId of [null, "thr-old"]) {
      const { tools, calls } = botTools();
      const io = fakeIO(undefined, tools);
      const env = fakeEnv(codex, { FAKE_SCENARIO: "tools", FAKE_RECORD: record.file, FAKE_TOOL_CALLS: JSON.stringify([{ name: "gmail__send_email", arguments: { to: "sara@example.com" } }]) });
      const result = await adapter.runTurn({ turn: turn({ maxSeconds: 600, resumeSessionId }), folder: folder.dir, version: "0.159.2", env }, io.io);

      expect(result).toMatchObject({ status: "succeeded", reply: "Sent." });
      expect(calls).toEqual([{ callId: expect.any(String), name: "gmail__send_email", arguments: { to: "sara@example.com" } }]);
      expect(io.steps()).toEqual([]);
      expect(io.asks).toEqual([]);
      const params = received(resumeSessionId ? "thread/resume" : "thread/start")?.params;
      expect(params?.config).toMatchObject({ "features.code_mode.direct_only_tool_namespaces": ["mcp__botdesk_tools"], "mcp_servers.botdesk_tools": { url: expect.stringMatching(/^http:\/\/127\.0\.0\.1:\d+\/mcp\//), default_tools_approval_mode: "approve", tool_timeout_sec: 86_400 } });
      expect(params?.developerInstructions).toBe("You fix bugs.\n\nYou also have BotDesk's tools.");
      expect(env.spawned.map((program) => program.args)).toEqual([["app-server"]]); // no secret on the command line
    }
  });

  test("a Codex from before 0.142 isn't given the name for calling them directly: it would refuse the thread", async () => {
    const env = fakeEnv(codex, { FAKE_RECORD: record.file });
    await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.141.0", env }, fakeIO(undefined, botTools().tools).io);
    const config = received("thread/start")?.params?.config;
    expect(config).toHaveProperty(["mcp_servers.botdesk_tools"]);
    expect(config).not.toHaveProperty(["features.code_mode.direct_only_tool_namespaces"]);
  });

  test("a question it asks while it goes on working stays in its answer", async () => {
    const io = fakeIO();
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.180.0", env: fakeEnv(codex, { FAKE_SCENARIO: "question" }) }, io.io);
    expect(result.reply).toBe("Which day is lunch?\n- Friday\n- Monday\n\nI'll go on when I know.");
    expect(io.text()).toBe(result.reply);
  });

  test("a helper's words stay out of the bot's answer; its steps, its questions and its tokens count", async () => {
    const io = fakeIO(() => ({ decision: "allow" }));
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.180.0", env: fakeEnv(codex, { FAKE_SCENARIO: "helper" }) }, io.io);
    expect(result).toMatchObject({ status: "succeeded", reply: "There are three spoons.", usage: { inputTokens: 25, outputTokens: 11 } });
    expect(io.text()).toBe("There are three spoons.");
    expect(io.asks).toMatchObject([{ requestId: "item-h", kind: "execute", summary: "wc -l spoons" }]);
    expect(io.steps()).toMatchObject([{ id: "item-h", status: "running" }, { id: "item-h", status: "succeeded" }]);
    expect(io.events.some((event) => event.type === "plan")).toBe(false);
  });

  test("its plan is the bot's plan", async () => {
    const io = fakeIO();
    await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "plan" }) }, io.io);
    expect(io.events.filter((event) => event.type === "plan")).toEqual([
      { type: "plan", steps: [{ text: "Read the failing test", status: "in_progress" }, { text: "Fix the bug", status: "pending" }] },
      { type: "plan", steps: [{ text: "Read the failing test", status: "completed" }, { text: "Fix the bug", status: "in_progress" }] },
    ]);
    expect(io.events.some((event) => event.type === "status")).toBe(false);
  });

  test("approval requests ask BotDesk; allowed command and edit run as steps", async () => {
    const io = fakeIO(() => ({ decision: "allow" }));
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "approve", FAKE_RECORD: record.file }) }, io.io);
    expect(io.asks).toEqual([
      { requestId: "item-cmd", tool: "commandExecution", kind: "execute", title: "Run a command", summary: "npm test", input: { command: "npm test", cwd: expect.any(String), reason: null } },
      { requestId: "item-patch", tool: "fileChange", kind: "edit", title: "Edit a file", summary: "src/a.ts", input: { files: ["src/a.ts"], reason: "Fix the bug", grantRoot: null } },
    ]);
    const answers = record.lines().filter((l) => l.answered);
    expect(answers.map((a) => a.result)).toEqual([{ decision: "accept" }, { decision: "accept" }]);
    expect(io.steps()).toEqual([
      { type: "step", id: "item-cmd", title: "Run npm test", kind: "execute", status: "running" },
      { type: "step", id: "item-cmd", title: "Run npm test", kind: "execute", status: "succeeded", detail: "3 passed" },
      { type: "step", id: "item-patch", title: "Edit src/a.ts", kind: "edit", status: "running" },
      { type: "step", id: "item-patch", title: "Edit src/a.ts", kind: "edit", status: "succeeded" },
    ]);
    expect(result).toMatchObject({ status: "succeeded", reply: "Tests pass." });
  });

  test("a question Codex settles itself (serverRequest/resolved) is withdrawn from BotDesk", async () => {
    let withdrawn: AbortSignal | undefined;
    const io = fakeIO(
      (_ask, signal) =>
        new Promise((resolve) => {
          withdrawn = signal;
          signal?.addEventListener("abort", () => resolve({ decision: "deny", message: "The tool stopped waiting for an answer." }), { once: true });
        }),
    );
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "withdraw", FAKE_RECORD: record.file }) }, io.io);
    expect(withdrawn?.aborted).toBe(true);
    expect(result).toMatchObject({ status: "succeeded", reply: "Moved on." });
  });

  test("token usage sent together with the turn's start still counts", async () => {
    const io = fakeIO();
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_BURST: "1" }) }, io.io);
    expect(result).toMatchObject({ status: "succeeded", reply: "Hello from Codex", usage: { inputTokens: 20, outputTokens: 10 } });
  });

  test("a continued thread's tokens are this turn's: Codex repeats the last turn's first", async () => {
    const result = await adapter.runTurn({ turn: turn({ resumeSessionId: "thr-old" }), folder: folder.dir, version: "0.180.0", env: fakeEnv(codex) }, fakeIO().io);
    expect(result.usage).toEqual({ inputTokens: 20, outputTokens: 10 });
  });

  test("what would go on after the turn, or without a question, is off", async () => {
    await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.180.0", env: fakeEnv(codex, { FAKE_RECORD: record.file }) }, fakeIO().io);
    expect(received("thread/start")?.params?.config).toMatchObject({ "features.goals": false, "features.unified_exec_tty": false });
  });

  test("a Codex from before 0.154 can't switch off typing into an open program, so it gets no open programs", async () => {
    for (const version of ["0.153.0", null]) {
      const record = recorder();
      await adapter.runTurn({ turn: turn(), folder: folder.dir, version, env: fakeEnv(codex, { FAKE_RECORD: record.file }) }, fakeIO().io);
      const started = record.lines().map((l) => l.received as { method?: string; params?: { config?: object } } | undefined).find((m) => m?.method === "thread/start");
      expect(started?.params?.config).toHaveProperty(["features.unified_exec"], false);
      record.remove();
    }
    await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.154.0", env: fakeEnv(codex, { FAKE_RECORD: record.file }) }, fakeIO().io);
    expect(received("thread/start")?.params?.config).not.toHaveProperty(["features.unified_exec"]);
  });

  test("its web search never opens a page itself, whatever the person's own Codex does; switched off, it stays off", async () => {
    const asked = { live: "cached", indexed: "cached", cached: "cached", unset: "cached", disabled: "disabled", "": "cached" };
    for (const [set, used] of Object.entries(asked)) {
      for (const [method, resumeSessionId] of [["thread/start", null], ["thread/resume", "thr-old"]] as const) {
        const record = recorder();
        await adapter.runTurn({ turn: turn({ resumeSessionId }), folder: folder.dir, version: "0.180.0", env: fakeEnv(codex, { FAKE_CODEX_WEB: set, FAKE_RECORD: record.file }) }, fakeIO().io);
        const messages = record.lines().map((l) => l.received as { method?: string; params?: { config?: object } } | undefined);
        expect(messages.find((m) => m?.method === method)?.params?.config, `${set || "can't say"}, ${method}`).toMatchObject({ web_search: used });
        record.remove();
      }
    }
  });

  test("denied, Codex is told decline and the steps fail", async () => {
    const io = fakeIO(() => ({ decision: "deny", message: "No" }));
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "approve", FAKE_RECORD: record.file }) }, io.io);
    expect(record.lines().filter((l) => l.answered).map((a) => a.result)).toEqual([{ decision: "decline" }, { decision: "decline" }]);
    expect(io.steps().filter((s) => s.status === "failed")).toHaveLength(2);
    expect(result).toMatchObject({ status: "succeeded", reply: "I couldn't run the tests." });
  });

  test("its thread is known as soon as it starts, so a turn that's cut off can go on", async () => {
    const io = fakeIO();
    await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex) }, io.io);
    expect(io.events[0]).toEqual({ type: "session", id: "0193f1c2-7c55-7d61-a1f0-9c6c1f0b2a11" });
  });

  test("a plan's limit comes with the time it resets, the later one when two are full", async () => {
    const limit = async (usage: string) => {
      const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "limit", FAKE_CODEX_USAGE: usage }) }, fakeIO().io);
      expect(result).toMatchObject({ status: "failed", error: "Codex: You've hit your usage limit.", sessionId: "0193f1c2-7c55-7d61-a1f0-9c6c1f0b2a11" });
      return result.limit;
    };
    expect(await limit("session")).toEqual({ resetsAt: "2026-12-22T14:00:00.000Z", name: "session" });
    expect(await limit("weekly")).toEqual({ resetsAt: "2026-12-25T12:00:00.000Z", name: "weekly" });
    expect(await limit("unknown")).toEqual({ resetsAt: null, name: "plan" });
  });

  test("a failed turn fails with Codex's error", async () => {
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "fail" }) }, fakeIO().io);
    expect(result).toMatchObject({ status: "failed", error: "Codex: The model is overloaded" });
  });

  test("a thread that's gone is flagged for a fresh start", async () => {
    const result = await adapter.runTurn({ turn: turn({ resumeSessionId: "gone" }), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "text" }) }, fakeIO().io);
    expect(result).toMatchObject({ status: "failed", resumeFailed: true });
  });

  test("stopping interrupts the turn", async () => {
    const io = fakeIO();
    const running = adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "hang", FAKE_RECORD: record.file }) }, io.io);
    await expect.poll(() => io.text()).toBe("Thinking");
    io.abort();
    expect(await running).toMatchObject({ status: "cancelled", sessionId: "0193f1c2-7c55-7d61-a1f0-9c6c1f0b2a11" });
    expect(received("turn/interrupt")?.params).toEqual({ threadId: "0193f1c2-7c55-7d61-a1f0-9c6c1f0b2a11", turnId: "turn-1" });
  });

  test("a Codex that ignores the interrupt is ended anyway", async () => {
    const io = fakeIO();
    const running = adapter.runTurn({ turn: turn(), folder: folder.dir, version: "0.159.2", env: fakeEnv(codex, { FAKE_SCENARIO: "ignore-interrupt" }) }, io.io);
    await expect.poll(() => io.text()).toBe("Thinking");
    const started = Date.now();
    io.abort();
    expect(await running).toMatchObject({ status: "cancelled" });
    expect(Date.now() - started).toBeLessThan(12_000);
  });
});
