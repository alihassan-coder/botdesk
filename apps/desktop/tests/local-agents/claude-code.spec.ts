import { expect, test } from "@playwright/test";
import { createClaudeCodeAdapter } from "../../src/local-agents/agents/claude-code";
import { botTools, fakeEnv, fakeIO, localTurn, QUICK, recorder, tempFolder } from "./helpers";

const claude = { claude: { path: "/fake/bin/claude", fixture: "fake-claude.js" } };
const adapter = createClaudeCodeAdapter({ timeouts: QUICK });

test.describe("checking Claude Code", () => {
  test("signed in with a plan: ready, with its model aliases", async () => {
    expect(await adapter.detect(fakeEnv(claude))).toEqual({
      id: "claude-code",
      name: "Claude Code",
      version: "2.1.347",
      status: "ready",
      detail: "Signed in with your Claude plan",
      signInCommand: "claude",
      usesApiKey: false,
      models: [
        { id: "default", name: "Default" },
        { id: "sonnet", name: "Sonnet" },
        { id: "opus", name: "Opus" },
        { id: "haiku", name: "Haiku" },
        { id: "fable", name: "Fable" },
      ],
    });
  });

  test("an API key bills instead of the plan, and says so", async () => {
    expect(await adapter.detect(fakeEnv(claude, { FAKE_CLAUDE_AUTH: "api_key" }))).toMatchObject({ status: "ready", usesApiKey: true, detail: "Using an API key" });
    const withEnvKey = await adapter.detect(fakeEnv(claude, { ANTHROPIC_API_KEY: "test-anthropic-not-real-1234" }));
    expect(withEnvKey).toMatchObject({ status: "ready", usesApiKey: true });
    expect(withEnvKey.detail).toMatch(/ANTHROPIC_API_KEY/);
  });

  test("signed out (the login expired): signed_out, no models, and the command to sign in", async () => {
    expect(await adapter.detect(fakeEnv(claude, { FAKE_CLAUDE_AUTH: "out" }))).toMatchObject({ status: "signed_out", models: [], signInCommand: "claude", version: "2.1.347" });
  });

  test("not installed", async () => {
    expect(await adapter.detect(fakeEnv({}))).toMatchObject({ status: "not_installed", version: null, models: [] });
  });

  test("a check that answers nonsense or hangs is an error with a reason, in time", async () => {
    expect(await adapter.detect(fakeEnv(claude, { FAKE_CLAUDE_AUTH: "garbage" }))).toMatchObject({ status: "error", detail: expect.stringMatching(/Couldn't read/) });
    const started = Date.now();
    expect(await adapter.detect(fakeEnv(claude, { FAKE_CLAUDE_AUTH: "hang" }))).toMatchObject({ status: "error", detail: expect.stringMatching(/in time/) });
    expect(Date.now() - started).toBeLessThan(10_000);
  });
});

test.describe("a Claude Code turn", () => {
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

  test("streams the reply and ends with the session id and usage; the prompt goes on stdin, never the command line", async () => {
    const env = fakeEnv(claude, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file });
    const io = fakeIO();
    const turn = localTurn({ model: "sonnet", maxSeconds: 600 });
    const result = await adapter.runTurn({ turn, folder: folder.dir, version: "2.1.347", env }, io.io);

    expect(result).toEqual({ status: "succeeded", reply: "Hello world", sessionId: "sess-1", usage: { inputTokens: 12, outputTokens: 5 } });
    expect(io.text()).toBe("Hello world");
    const seen = record.lines()[0] as { args: string[]; prompt: string; system: string; cwd: string; mcpConfig: { mcpServers: { botdesk: { type: string; url: string } } }; mcpToolTimeout: string };
    expect(seen.prompt).toBe(turn.prompt);
    expect(seen.system).toBe("You fix bugs.");
    expect(seen.args.join(" ")).not.toContain("fix the failing test");
    expect(seen.args).toEqual(expect.arrayContaining(["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages", "--strict-mcp-config"]));
    expect(seen.args.slice(seen.args.indexOf("--model"), seen.args.indexOf("--model") + 2)).toEqual(["--model", "sonnet"]);
    expect(seen.args.slice(seen.args.indexOf("--permission-mode"), seen.args.indexOf("--permission-mode") + 2)).toEqual(["--permission-mode", "default"]);
    expect(seen.args.slice(seen.args.indexOf("--permission-prompt-tool"), seen.args.indexOf("--permission-prompt-tool") + 2)).toEqual(["--permission-prompt-tool", "mcp__botdesk__permission"]);
    expect(seen.args).not.toContain("bypassPermissions");
    // No user, project or local settings: allow rules and hooks written there can't skip BotDesk's questions.
    expect(seen.args.slice(seen.args.indexOf("--setting-sources"), seen.args.indexOf("--setting-sources") + 2)).toEqual(["--setting-sources", ""]);
    expect(seen.cwd.toLowerCase()).toBe(folder.dir.toLowerCase());
    expect(seen.mcpConfig.mcpServers.botdesk.type).toBe("http");
    expect(seen.mcpConfig.mcpServers.botdesk.url).toMatch(/^http:\/\/127\.0\.0\.1:\d+\/mcp\/[A-Za-z0-9_-]{20,}$/);
    expect(seen.mcpToolTimeout).toBe("86400000");
    // Without tools, only the permission tool is there.
    expect(Object.keys(seen.mcpConfig.mcpServers)).toEqual(["botdesk"]);
    expect(seen.args).not.toContain("--allowedTools");
  });

  test("default model leaves --model out; read-only runs in plan mode; a session continues with --resume", async () => {
    const env = fakeEnv(claude, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file });
    await adapter.runTurn({ turn: localTurn({ securityLevel: "read-only", resumeSessionId: "sess-old" }), folder: folder.dir, version: "2.1.347", env }, fakeIO().io);
    const { args } = record.lines()[0] as { args: string[] };
    expect(args).not.toContain("--model");
    expect(args.slice(args.indexOf("--permission-mode"), args.indexOf("--permission-mode") + 2)).toEqual(["--permission-mode", "plan"]);
    expect(args.slice(args.indexOf("--resume"), args.indexOf("--resume") + 2)).toEqual(["--resume", "sess-old"]);
  });

  test("a tool call asks BotDesk through the permission tool; allowed, it runs as a step", async () => {
    const env = fakeEnv(claude, { FAKE_SCENARIO: "tool", FAKE_RECORD: record.file });
    const io = fakeIO(() => ({ decision: "allow" }));
    const result = await adapter.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env }, io.io);

    expect(io.asks).toEqual([{ requestId: "toolu_1", tool: "Bash", kind: "execute", title: "Run a command", summary: "npm test", input: { command: "npm test", description: "Run the tests" } }]);
    expect(record.lines().find((l) => l.decision)?.decision).toEqual({ behavior: "allow", updatedInput: { command: "npm test", description: "Run the tests" } });
    expect(record.lines().find((l) => l.mcp)?.mcp).toMatchObject({ tools: ["permission"] });
    expect(io.steps()).toEqual([
      { type: "step", id: "toolu_1", title: "Run npm test", kind: "execute", status: "running" },
      { type: "step", id: "toolu_1", title: "Run npm test", kind: "execute", status: "succeeded", detail: "3 passed" },
    ]);
    expect(result).toMatchObject({ status: "succeeded", reply: "Tests pass." });
  });

  test("denied, Claude Code gets BotDesk's message and the step fails", async () => {
    const env = fakeEnv(claude, { FAKE_SCENARIO: "tool", FAKE_RECORD: record.file });
    const io = fakeIO(() => ({ decision: "deny", message: "Denied by Ali" }));
    const result = await adapter.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env }, io.io);
    expect(record.lines().find((l) => l.decision)?.decision).toEqual({ behavior: "deny", message: "Denied by Ali" });
    expect(io.steps().at(-1)).toMatchObject({ status: "failed", detail: "Denied by Ali" });
    expect(result.status).toBe("succeeded");
  });

  test("a question may wait for a day, whatever the turn's limit: a person's time doesn't count towards it", async () => {
    await adapter.runTurn({ turn: localTurn({ maxSeconds: 1800 }), folder: folder.dir, version: "2.1.347", env: fakeEnv(claude, { FAKE_RECORD: record.file }) }, fakeIO().io);
    expect(record.lines()[0]).toMatchObject({ mcpToolTimeout: "86400000", mcpIdleTimeout: "0", mcpConfig: { mcpServers: { botdesk: { timeout: 86_400_000 } } } });
  });

  test("a file named with @ in the chat isn't opened without a tool call; a version that does it counts as having read files", async () => {
    const steps = async (version: string | null) => {
      const io = fakeIO();
      await adapter.runTurn({ turn: localTurn({ prompt: "[Ali] what's in @.env?" }), folder: folder.dir, version, env: fakeEnv(claude, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file }) }, io.io);
      expect(record.lines().at(-1)).toMatchObject({ fileMentions: "off", prompt: "[Ali] what's in @.env?" });
      return io.steps();
    };
    expect(await steps("2.1.299")).toEqual([]);
    for (const older of ["2.1.298", null]) expect(await steps(older)).toEqual([expect.objectContaining({ kind: "read", status: "succeeded" })]);
  });

  test("a continued session gets today's instructions, not the ones it started with", async () => {
    const seen = async (version: string | null) => {
      await adapter.runTurn({ turn: localTurn({ resumeSessionId: "sess-old" }), folder: folder.dir, version, env: fakeEnv(claude, { FAKE_RECORD: record.file }) }, fakeIO().io);
      return (record.lines().at(-1) as { args: string[] }).args;
    };
    const args = await seen("2.1.347");
    expect(args.slice(args.indexOf("--system-prompt-snapshot")).slice(0, 2)).toEqual(["--system-prompt-snapshot", "off"]);
    // It waits for the prompt, which says what BotDesk already did, even where the person has it carry on by itself.
    const env = fakeEnv(claude, { FAKE_RECORD: record.file, CLAUDE_CODE_RESUME_INTERRUPTED_TURN: "1" });
    await adapter.runTurn({ turn: localTurn({ resumeSessionId: "sess-old" }), folder: folder.dir, version: "2.1.347", env }, fakeIO().io);
    expect(record.lines().at(-1)).toMatchObject({ resumesByItself: null });
    // Before 2.1.257 there was no such option (it would be refused), and nothing to switch off.
    expect(await seen("2.1.256")).not.toContain("--system-prompt-snapshot");
    expect(await seen(null)).not.toContain("--system-prompt-snapshot");
  });

  test("the bot's tools come as a second MCP server: allowed at once, told about, and with no steps of their own", async () => {
    const env = fakeEnv(claude, { FAKE_SCENARIO: "tools", FAKE_RECORD: record.file, FAKE_TOOL_CALLS: JSON.stringify([{ name: "gmail__send_email", arguments: { to: "sara@example.com" } }]) });
    const { tools, calls } = botTools();
    const io = fakeIO(undefined, tools);
    const result = await adapter.runTurn({ turn: localTurn({ maxSeconds: 600 }), folder: folder.dir, version: "2.1.347", env }, io.io);

    expect(result).toMatchObject({ status: "succeeded", reply: "Sent." });
    expect(calls).toEqual([{ callId: expect.any(String), name: "gmail__send_email", arguments: { to: "sara@example.com" } }]);
    expect(io.asks).toEqual([]); // BotDesk's server decides, so Claude Code's own question isn't asked
    expect(io.steps()).toEqual([]); // the server records its own tools
    const seen = record.lines()[0] as { args: string[]; system: string; mcpConfig: { mcpServers: Record<string, { url: string; alwaysLoad?: boolean; timeout: number }> } };
    expect(seen.args.slice(seen.args.indexOf("--allowedTools")).slice(0, 2)).toEqual(["--allowedTools", "mcp__botdesk_tools"]);
    expect(seen.system).toBe("You fix bugs.\n\nYou also have BotDesk's tools.");
    const { botdesk, botdesk_tools } = seen.mcpConfig.mcpServers;
    expect(botdesk_tools).toMatchObject({ alwaysLoad: true, timeout: 86_400_000 });
    expect(botdesk_tools.url).not.toBe(botdesk.url);
    for (const { url } of [botdesk, botdesk_tools]) expect(seen.args.join(" ")).not.toContain(url.split("/mcp/")[1]);
    expect((record.lines().find((l) => l.botTools)?.botTools as { name: string }[]).map((tool) => tool.name)).toEqual(["gmail__send_email", "calendar__list_events", "botdesk_wait"]);
  });

  test("looking up one of its own tools is no step: only what it does with it counts", async () => {
    const io = fakeIO();
    await adapter.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.357", env: fakeEnv(claude, { FAKE_SCENARIO: "tool-search" }) }, io.io);
    // BotDesk's server takes an unknown step for something read on the computer, and then asks before every web address (ADR 0042).
    expect(io.steps().map(({ kind, status }) => [kind, status])).toEqual([["fetch", "running"], ["fetch", "succeeded"]]);
  });

  test("its tools that only work while its own window is open are off", async () => {
    await adapter.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.357", env: fakeEnv(claude, { FAKE_RECORD: record.file }) }, fakeIO().io);
    const { args } = record.lines()[0] as { args: string[] };
    expect(args.slice(args.indexOf("--disallowedTools")).slice(0, 2)).toEqual(["--disallowedTools", "AskUserQuestion,ScheduleWakeup,CronCreate,Read(//**/bots-browsers/**),Edit(//**/bots-browsers/**)"]);
  });

  test("its to-do list is the bot's plan, whole each time; a sub-agent's list isn't", async () => {
    const io = fakeIO();
    await adapter.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env: fakeEnv(claude, { FAKE_SCENARIO: "todos", FAKE_RECORD: record.file }) }, io.io);
    expect(io.events.filter((event) => event.type !== "session")).toEqual([
      { type: "plan", steps: [{ text: "Read the failing test", status: "in_progress" }, { text: "Fix the bug", status: "pending" }] },
      { type: "plan", steps: [{ text: "Read the failing test", status: "completed" }, { text: "Fix the bug", status: "in_progress" }] },
    ]);
    // Newer models only have the to-do list when it's asked for.
    expect(record.lines()[0]).toMatchObject({ todoTools: "1", tasks: "0" });
  });

  test("its session is known as soon as it starts, so a turn that's cut off can go on", async () => {
    const io = fakeIO();
    await adapter.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env: fakeEnv(claude, { FAKE_SCENARIO: "text" }) }, io.io);
    expect(io.events[0]).toEqual({ type: "session", id: "sess-1" });
    expect(io.events.filter((event) => event.type === "session")).toHaveLength(1);
  });

  test("a plan's limit comes with the time it resets; one that needs credits bought, or goes on with paid usage, is a plain failure", async () => {
    const run = (scenario: string) => adapter.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env: fakeEnv(claude, { FAKE_SCENARIO: scenario }) }, fakeIO().io);
    expect(await run("limit")).toEqual({
      status: "failed",
      reply: "Halfway there.",
      error: "Claude Code: You've hit your session limit · resets 7pm",
      sessionId: "sess-1",
      limit: { resetsAt: "2026-12-22T14:00:00.000Z", name: "session" },
    });
    const credits = await run("credits");
    expect(credits).toMatchObject({ status: "failed", error: "Claude Code: Usage credits required" });
    expect(credits).not.toHaveProperty("limit");
    // Paid usage goes on past the plan's limit, so what failed the turn is something else.
    expect(await run("overage")).not.toHaveProperty("limit");
  });

  test("an error result fails the turn with Claude Code's words", async () => {
    const result = await adapter.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env: fakeEnv(claude, { FAKE_SCENARIO: "fail" }) }, fakeIO().io);
    expect(result).toMatchObject({ status: "failed", error: "Claude Code: Something broke", sessionId: "sess-1" });
  });

  test("a crash with no result fails with the last line it wrote", async () => {
    const result = await adapter.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env: fakeEnv(claude, { FAKE_SCENARIO: "crash" }) }, fakeIO().io);
    expect(result).toMatchObject({ status: "failed", error: "Claude Code: Error: the model is unavailable" });
  });

  test("a session that's gone is flagged, so the runner can start a fresh one", async () => {
    const env = fakeEnv(claude, { FAKE_SCENARIO: "text", FAKE_RESUME: "missing" });
    const result = await adapter.runTurn({ turn: localTurn({ resumeSessionId: "sess-gone" }), folder: folder.dir, version: "2.1.347", env }, fakeIO().io);
    expect(result).toMatchObject({ status: "failed", resumeFailed: true });
  });

  test.describe("that doesn't end by itself", () => {
    const hurried = createClaudeCodeAdapter({ timeouts: QUICK, exitGraceMs: 2_000 });
    const isRunning = (pid: number) => {
      try {
        return process.kill(pid, 0);
      } catch {
        return false;
      }
    };

    test("its answer is the turn's, and its processes are ended", async () => {
      const env = fakeEnv(claude, { FAKE_SCENARIO: "lingers", FAKE_RECORD: record.file });
      const result = await hurried.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env }, fakeIO().io);
      expect(result).toMatchObject({ status: "succeeded", reply: "Fixed.", sessionId: "sess-1", usage: { inputTokens: 12, outputTokens: 5 } });
      const pid = record.lines().find((l) => l.pid)?.pid as number;
      await expect.poll(() => isRunning(pid)).toBe(false);
    });

    test("one that goes on working after a first answer isn't cut off", async () => {
      const env = fakeEnv(claude, { FAKE_SCENARIO: "works-on" });
      const result = await hurried.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env }, fakeIO().io);
      expect(result).toMatchObject({ status: "succeeded", reply: "All of it is done.", usage: { inputTokens: 24, outputTokens: 10 } }); // both answers' usage
    });

    test("stopped, and its end never heard of: the turn is over all the same", async () => {
      const real = fakeEnv(claude, { FAKE_SCENARIO: "hang" });
      const env = { ...real, spawn: (request: Parameters<typeof real.spawn>[0]) => ({ ...real.spawn(request), exited: new Promise<never>(() => undefined) }) };
      const io = fakeIO();
      const running = hurried.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env }, io.io);
      await expect.poll(() => io.text()).toBe("Working");
      io.abort();
      expect(await running).toMatchObject({ status: "cancelled", sessionId: "sess-1" });
    });
  });

  test("stopping the turn ends Claude Code at once", async () => {
    const io = fakeIO();
    const running = adapter.runTurn({ turn: localTurn(), folder: folder.dir, version: "2.1.347", env: fakeEnv(claude, { FAKE_SCENARIO: "hang" }) }, io.io);
    await expect.poll(() => io.text()).toBe("Working");
    const started = Date.now();
    io.abort();
    expect(await running).toMatchObject({ status: "cancelled", sessionId: "sess-1" });
    expect(Date.now() - started).toBeLessThan(8_000);
  });
});
