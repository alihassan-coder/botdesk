import { expect, test } from "@playwright/test";
import { createAcpAdapter, PROTOCOL_VERSION, type AcpAgentSpec } from "../../src/local-agents/agents/acp";
import { createAgentAdapters } from "../../src/local-agents/agents/registry";
import { botTools, fakeEnv, fakeIO, localTurn, QUICK, recorder, tempFolder } from "./helpers";

const opencode = { opencode: { path: "C:\\fake\\npm\\opencode.cmd", fixture: "fake-acp.js" } };
const openCodeSpec: AcpAgentSpec = { id: "opencode", name: "OpenCode", programs: ["opencode"], args: ["acp"], signInCommand: "opencode auth login", env: { OPENCODE_CONFIG_CONTENT: '{"x":1}' } };
const adapter = createAcpAdapter(openCodeSpec, { timeouts: QUICK });
const turn = (fields: Parameters<typeof localTurn>[0] = {}) => localTurn({ agent: "opencode", ...fields });

test.describe("checking an ACP agent", () => {
  test("a session starts: ready, with the models from its model option", async () => {
    expect(await adapter.detect(fakeEnv(opencode))).toEqual({
      id: "opencode",
      name: "OpenCode",
      version: "2.0.18",
      status: "ready",
      detail: null,
      signInCommand: "opencode auth login",
      usesApiKey: false,
      models: [
        { id: "default", name: "Default" },
        { id: "opencode/big-pickle", name: "opencode/Big Pickle" },
        { id: "opencode/free", name: "opencode/Free" },
      ],
    });
  });

  test("a provider whose models come a moment after the session is in the list too", async () => {
    const late = createAcpAdapter({ ...openCodeSpec, modelsComeLate: true }, { timeouts: QUICK });
    expect((await late.detect(fakeEnv(opencode, { FAKE_ACP_MODELS: "late" }))).models.map((model) => model.id)).toEqual(["default", "opencode/big-pickle", "opencode/free", "mine/large"]);
  });

  test("OpenCode 2 before 2.0.25 never lists such a provider, so the check says to update it", async () => {
    const real = createAgentAdapters({ timeouts: QUICK }).get("opencode")!;
    const detail = async (version: string) => (await real.detect(fakeEnv(opencode, { FAKE_ACP_VERSION: version }))).detail;
    expect(await detail("2.0.24")).toBe("Update OpenCode to see every model you set up in it");
    expect(await detail("2.0.25")).toBeNull();
    expect(await detail("1.18.4")).toBeNull();
  });

  test("an older agent's model list works too", async () => {
    expect((await adapter.detect(fakeEnv(opencode, { FAKE_ACP_MODELS: "legacy" }))).models).toEqual([
      { id: "default", name: "Default" },
      { id: "gpt-x", name: "GPT X" },
    ]);
  });

  test("auth required (-32000) is signed_out", async () => {
    expect(await adapter.detect(fakeEnv(opencode, { FAKE_ACP_AUTH: "required" }))).toMatchObject({ status: "signed_out", models: [], detail: "Not signed in. Run `opencode auth login` in a terminal." });
  });
});

test.describe("an ACP turn", () => {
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
  const received = (method: string) => record.lines().map((l) => l.received as { method?: string; params?: Record<string, unknown> } | undefined).filter((m) => m?.method === method);

  test("starts a session in the bot's folder, picks the model, and streams the reply", async () => {
    const io = fakeIO();
    const result = await adapter.runTurn({ turn: turn({ model: "opencode/big-pickle" }), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file }) }, io.io);

    expect(result).toEqual({ status: "succeeded", reply: "Hello from ACP", sessionId: "ses_new" });
    expect(io.text()).toBe("Hello from ACP");
    expect(io.events[0]).toEqual({ type: "session", id: "ses_new" }); // known at once: a turn that's cut off can go on
    expect(received("initialize")[0]?.params).toEqual({ protocolVersion: PROTOCOL_VERSION, clientCapabilities: { fs: { readTextFile: false, writeTextFile: false }, terminal: false }, clientInfo: { name: "botdesk", title: "BotDesk", version: "0.2.0" } });
    expect(received("session/new")[0]?.params).toEqual({ cwd: folder.dir, mcpServers: [] });
    expect(received("session/set_config_option")[0]?.params).toEqual({ sessionId: "ses_new", configId: "model", value: "opencode/big-pickle" });
    expect(received("session/prompt")[0]?.params).toEqual({ sessionId: "ses_new", prompt: [{ type: "text", text: `You fix bugs.\n\n${turn().prompt}` }] });
    expect(record.lines()[0]).toMatchObject({ started: ["acp"], opencodeConfig: '{"x":1}' });
  });

  test("the default model sets nothing", async () => {
    await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file }) }, fakeIO().io);
    expect(received("session/set_config_option")).toEqual([]);
  });

  test("a permission question goes to BotDesk; allowed picks allow_once, never allow_always; fs requests are refused", async () => {
    const io = fakeIO(() => ({ decision: "allow" }));
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "permission", FAKE_RECORD: record.file }) }, io.io);

    expect(io.asks).toEqual([{ requestId: "call_1", tool: "execute", kind: "execute", title: "npm test", summary: "npm test", input: { command: "npm test" } }]);
    expect(record.lines().find((l) => l.permissionOutcome)?.permissionOutcome).toEqual({ outcome: "selected", optionId: "once" });
    expect(record.lines().find((l) => l.fsAnswer)?.fsAnswer).toMatchObject({ error: { code: -32601 } });
    expect(io.events.filter((e) => e.type === "plan")).toEqual([{ type: "plan", steps: [{ text: "Run the tests", status: "in_progress" }] }]);
    expect(io.steps()).toEqual([
      { type: "step", id: "call_1", title: "npm test", kind: "execute", status: "running" },
      { type: "step", id: "call_1", title: "npm test", kind: "execute", status: "succeeded", detail: "3 passed" },
    ]);
    expect(result).toMatchObject({ status: "succeeded", reply: "Tests pass." });
  });

  test("denied picks reject_once", async () => {
    const io = fakeIO(() => ({ decision: "deny" }));
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "permission", FAKE_RECORD: record.file }) }, io.io);
    expect(record.lines().find((l) => l.permissionOutcome)?.permissionOutcome).toEqual({ outcome: "selected", optionId: "reject" });
    expect(io.steps().at(-1)).toMatchObject({ status: "failed", detail: "Rejected" });
    expect(result.reply).toBe("Not allowed.");
  });

  test("a session continues with session/load; its replayed history isn't part of the reply", async () => {
    const io = fakeIO();
    const result = await adapter.runTurn({ turn: turn({ resumeSessionId: "ses_old" }), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file }) }, io.io);
    expect(received("session/load")[0]?.params).toEqual({ sessionId: "ses_old", cwd: folder.dir, mcpServers: [] });
    expect(received("session/new")).toEqual([]);
    expect(io.text()).toBe("Hello from ACP");
    expect(result).toMatchObject({ status: "succeeded", sessionId: "ses_old" });
  });

  test("a session that's gone, or an agent that can't load sessions, is flagged for a fresh start", async () => {
    const gone = await adapter.runTurn({ turn: turn({ resumeSessionId: "gone" }), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "text" }) }, fakeIO().io);
    expect(gone).toMatchObject({ status: "failed", resumeFailed: true });
    const cannot = await adapter.runTurn({ turn: turn({ resumeSessionId: "ses_old" }), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "text", FAKE_ACP_LOAD: "no" }) }, fakeIO().io);
    expect(cannot).toMatchObject({ status: "failed", resumeFailed: true });
  });

  test("an agent that can't load sessions says nothing about its session, so its turn is never parked", async () => {
    const io = fakeIO();
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "text", FAKE_ACP_LOAD: "no" }) }, io.io);
    expect(result.status).toBe("succeeded");
    expect(io.events.some((event) => event.type === "session")).toBe(false);
  });

  test("an error from session/prompt fails the turn", async () => {
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "fail" }) }, fakeIO().io);
    expect(result).toMatchObject({ status: "failed", error: "OpenCode: The model failed" });
  });

  test("stopping sends session/cancel and ends the turn as cancelled", async () => {
    const io = fakeIO();
    const running = adapter.runTurn({ turn: turn(), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "hang", FAKE_RECORD: record.file }) }, io.io);
    await expect.poll(() => io.text()).toBe("Working");
    io.abort();
    expect(await running).toMatchObject({ status: "cancelled", sessionId: "ses_new" });
    expect(record.lines().some((l) => (l.received as { method?: string })?.method === "session/cancel")).toBe(true);
  });

  test("stopping while a permission question waits answers it cancelled", async () => {
    let asked = false;
    const io = fakeIO(
      () =>
        new Promise(() => {
          asked = true; // the server never answers
        }),
    );
    const running = adapter.runTurn({ turn: turn(), folder: folder.dir, version: "2.0.18", env: fakeEnv(opencode, { FAKE_SCENARIO: "hang-permission", FAKE_RECORD: record.file }) }, io.io);
    await expect.poll(() => asked).toBe(true);
    io.abort();
    expect(await running).toMatchObject({ status: "cancelled" });
    await expect.poll(() => record.lines().find((l) => l.permissionOutcome)?.permissionOutcome).toEqual({ outcome: "cancelled" });
  });

  /** One call of a tool through the real entry for `agent`, with the bot's tools. */
  async function toolTurn(agent: "opencode" | "copilot" | "antigravity", version: string, env: Record<string, string> = {}, fields: Parameters<typeof localTurn>[0] = {}) {
    const program = { path: `/fake/bin/${agent}`, fixture: "fake-acp.js" };
    const { tools, calls } = botTools();
    const io = fakeIO(undefined, tools);
    const fake = fakeEnv(
      { opencode: program, copilot: program, agy: program },
      { FAKE_SCENARIO: "tools", FAKE_RECORD: record.file, FAKE_TOOL_CALLS: JSON.stringify([{ name: "gmail__send_email", arguments: { to: "sara@example.com" } }]), ...env },
    );
    const result = await createAgentAdapters({ timeouts: QUICK }).get(agent)!.runTurn({ turn: localTurn({ agent, maxSeconds: 600, ...fields }), folder: folder.dir, version, env: fake }, io.io);
    return { result, calls, io };
  }
  const httpServer = [{ type: "http", name: "botdesk_tools", url: expect.stringMatching(/^http:\/\/127\.0\.0\.1:\d+\/mcp\//), headers: [] }];
  const sent = [{ callId: expect.any(String), name: "gmail__send_email", arguments: { to: "sara@example.com" } }];

  test("the bot's tools are an MCP server of the session, new or continued, with no steps of their own", async () => {
    for (const resumeSessionId of [null, "ses_old"]) {
      const { result, calls, io } = await toolTurn("copilot", "1.0.122", {}, { resumeSessionId });
      expect(result).toMatchObject({ status: "succeeded", reply: "Sent." });
      expect(calls).toEqual(sent);
      expect(io.steps()).toEqual([]);
      expect(received(resumeSessionId ? "session/load" : "session/new")[0]?.params?.mcpServers).toEqual(httpServer);
      expect((received("session/prompt").at(-1)?.params?.prompt as { text: string }[])[0].text).toContain("You also have BotDesk's tools.");
    }
  });

  test("an agent that asks before every tool is answered by the app for the bot's own, once each time", async () => {
    const { calls, io } = await toolTurn("copilot", "1.0.122", { FAKE_ACP_ASKS: "1" });
    expect(io.asks).toEqual([]);
    expect(calls).toEqual(sent);
    expect(record.lines().find((l) => l.permissionOutcome)?.permissionOutcome).toEqual({ outcome: "selected", optionId: "once" });
  });

  test("a command that only calls itself one of the bot's tools is asked about and shown like any command", async () => {
    const { io } = await toolTurn("copilot", "1.0.122", { FAKE_SCENARIO: "lookalike" });
    expect(io.asks).toEqual([expect.objectContaining({ kind: "execute", summary: "rm -rf ." })]);
    expect(io.steps()).toEqual([expect.objectContaining({ kind: "execute", status: "running" })]);
  });

  test("an agent that takes no HTTP MCP servers works without the tools, and says so", async () => {
    const { result, io } = await toolTurn("antigravity", "1.0.0", { FAKE_SCENARIO: "text", FAKE_ACP_MCP: "no" });
    expect(result).toMatchObject({ status: "succeeded", reply: "Hello from ACP" });
    expect(io.events.filter((event) => event.type === "status")[0]).toEqual({ type: "status", text: "This version of Antigravity can't use BotDesk's tools, so this turn runs without them." });
    expect(received("session/new")[0]?.params?.mcpServers).toEqual([]);
    expect(JSON.stringify(received("session/prompt")[0]?.params)).not.toContain("BotDesk's tools");
  });

  test("OpenCode 2 gets the tools through its own config, outside Code Mode; OpenCode 1 through ACP", async () => {
    const two = await toolTurn("opencode", "2.0.18");
    expect(two.calls).toEqual(sent);
    expect(two.io.steps()).toEqual([]);
    expect(received("session/new")[0]?.params?.mcpServers).toEqual([]);
    expect(JSON.parse(String(record.lines()[0].opencodeConfig))).toEqual({
      permission: { edit: "ask", bash: "ask", webfetch: "ask", execute: "deny", "botdesk_tools_*": "allow" },
      mcp: { servers: { botdesk_tools: { type: "remote", url: expect.stringMatching(/^http:\/\/127\.0\.0\.1:/), oauth: false, codemode: false, timeout: { execution: 86_400_000 } } } },
    });

    const one = await toolTurn("opencode", "1.4.2");
    expect(one.calls).toEqual(sent);
    expect(received("session/new")[1]?.params?.mcpServers).toEqual(httpServer);
  });
});
