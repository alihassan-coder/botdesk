import { expect, test } from "@playwright/test";
import { createClaudeCodeAdapter } from "../../src/local-agents/agents/claude-code";
import { fakeEnv, fakeIO, localTurn, QUICK, recorder, tempFolder } from "./helpers";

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
    const result = await adapter.runTurn({ turn, folder: folder.dir, env }, io.io);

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
    expect(seen.mcpToolTimeout).toBe("600000");
  });

  test("default model leaves --model out; read-only runs in plan mode; a session continues with --resume", async () => {
    const env = fakeEnv(claude, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file });
    await adapter.runTurn({ turn: localTurn({ securityLevel: "read-only", resumeSessionId: "sess-old" }), folder: folder.dir, env }, fakeIO().io);
    const { args } = record.lines()[0] as { args: string[] };
    expect(args).not.toContain("--model");
    expect(args.slice(args.indexOf("--permission-mode"), args.indexOf("--permission-mode") + 2)).toEqual(["--permission-mode", "plan"]);
    expect(args.slice(args.indexOf("--resume"), args.indexOf("--resume") + 2)).toEqual(["--resume", "sess-old"]);
  });

  test("the permission tool's timeout stays within a day, however long the turn says it is", async () => {
    const env = fakeEnv(claude, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file });
    await adapter.runTurn({ turn: localTurn({ maxSeconds: 1e12 }), folder: folder.dir, env }, fakeIO().io);
    expect((record.lines()[0] as { mcpToolTimeout: string }).mcpToolTimeout).toBe("86400000");
  });

  test("a tool call asks BotDesk through the permission tool; allowed, it runs as a step", async () => {
    const env = fakeEnv(claude, { FAKE_SCENARIO: "tool", FAKE_RECORD: record.file });
    const io = fakeIO(() => ({ decision: "allow" }));
    const result = await adapter.runTurn({ turn: localTurn(), folder: folder.dir, env }, io.io);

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
    const result = await adapter.runTurn({ turn: localTurn(), folder: folder.dir, env }, io.io);
    expect(record.lines().find((l) => l.decision)?.decision).toEqual({ behavior: "deny", message: "Denied by Ali" });
    expect(io.steps().at(-1)).toMatchObject({ status: "failed", detail: "Denied by Ali" });
    expect(result.status).toBe("succeeded");
  });

  test("an error result fails the turn with Claude Code's words", async () => {
    const result = await adapter.runTurn({ turn: localTurn(), folder: folder.dir, env: fakeEnv(claude, { FAKE_SCENARIO: "fail" }) }, fakeIO().io);
    expect(result).toMatchObject({ status: "failed", error: "Claude Code: Something broke", sessionId: "sess-1" });
  });

  test("a crash with no result fails with the last line it wrote", async () => {
    const result = await adapter.runTurn({ turn: localTurn(), folder: folder.dir, env: fakeEnv(claude, { FAKE_SCENARIO: "crash" }) }, fakeIO().io);
    expect(result).toMatchObject({ status: "failed", error: "Claude Code: Error: the model is unavailable" });
  });

  test("a session that's gone is flagged, so the runner can start a fresh one", async () => {
    const env = fakeEnv(claude, { FAKE_SCENARIO: "text", FAKE_RESUME: "missing" });
    const result = await adapter.runTurn({ turn: localTurn({ resumeSessionId: "sess-gone" }), folder: folder.dir, env }, fakeIO().io);
    expect(result).toMatchObject({ status: "failed", resumeFailed: true });
  });

  test("stopping the turn ends Claude Code at once", async () => {
    const io = fakeIO();
    const running = adapter.runTurn({ turn: localTurn(), folder: folder.dir, env: fakeEnv(claude, { FAKE_SCENARIO: "hang" }) }, io.io);
    await expect.poll(() => io.text()).toBe("Working");
    const started = Date.now();
    io.abort();
    expect(await running).toMatchObject({ status: "cancelled", sessionId: "sess-1" });
    expect(Date.now() - started).toBeLessThan(8_000);
  });
});
