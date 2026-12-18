import { expect, test } from "@playwright/test";
import { createAcpAdapter, PROTOCOL_VERSION } from "../../src/local-agents/agents/acp";
import { fakeEnv, fakeIO, localTurn, QUICK, recorder, tempFolder } from "./helpers";

const opencode = { opencode: { path: "C:\\fake\\npm\\opencode.cmd", fixture: "fake-acp.js" } };
const adapter = createAcpAdapter({ id: "opencode", name: "OpenCode", programs: ["opencode"], args: ["acp"], signInCommand: "opencode auth login", env: { OPENCODE_CONFIG_CONTENT: '{"x":1}' } }, { timeouts: QUICK });
const turn = (fields: Parameters<typeof localTurn>[0] = {}) => localTurn({ agent: "opencode", ...fields });

test.describe("checking an ACP agent", () => {
  test("a session starts: ready, with the models from its model option", async () => {
    expect(await adapter.detect(fakeEnv(opencode))).toEqual({
      id: "opencode",
      name: "OpenCode",
      version: "2.0.18",
      status: "ready",
      detail: "Ready, with 2 models",
      signInCommand: "opencode auth login",
      usesApiKey: false,
      models: [
        { id: "default", name: "Default" },
        { id: "opencode/big-pickle", name: "opencode/Big Pickle" },
        { id: "opencode/free", name: "opencode/Free" },
      ],
    });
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
    const result = await adapter.runTurn({ turn: turn({ model: "opencode/big-pickle" }), folder: folder.dir, env: fakeEnv(opencode, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file }) }, io.io);

    expect(result).toEqual({ status: "succeeded", reply: "Hello from ACP", sessionId: "ses_new" });
    expect(io.text()).toBe("Hello from ACP");
    expect(received("initialize")[0]?.params).toEqual({ protocolVersion: PROTOCOL_VERSION, clientCapabilities: { fs: { readTextFile: false, writeTextFile: false }, terminal: false }, clientInfo: { name: "botdesk", title: "BotDesk", version: "0.2.0" } });
    expect(received("session/new")[0]?.params).toEqual({ cwd: folder.dir, mcpServers: [] });
    expect(received("session/set_config_option")[0]?.params).toEqual({ sessionId: "ses_new", configId: "model", value: "opencode/big-pickle" });
    expect(received("session/prompt")[0]?.params).toEqual({ sessionId: "ses_new", prompt: [{ type: "text", text: `You fix bugs.\n\n${turn().prompt}` }] });
    expect(record.lines()[0]).toMatchObject({ started: ["acp"], opencodeConfig: '{"x":1}' });
  });

  test("the default model sets nothing", async () => {
    await adapter.runTurn({ turn: turn(), folder: folder.dir, env: fakeEnv(opencode, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file }) }, fakeIO().io);
    expect(received("session/set_config_option")).toEqual([]);
  });

  test("a permission question goes to BotDesk; allowed picks allow_once, never allow_always; fs requests are refused", async () => {
    const io = fakeIO(() => ({ decision: "allow" }));
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, env: fakeEnv(opencode, { FAKE_SCENARIO: "permission", FAKE_RECORD: record.file }) }, io.io);

    expect(io.asks).toEqual([{ requestId: "call_1", tool: "execute", kind: "execute", title: "npm test", summary: "npm test", input: { command: "npm test" } }]);
    expect(record.lines().find((l) => l.permissionOutcome)?.permissionOutcome).toEqual({ outcome: "selected", optionId: "once" });
    expect(record.lines().find((l) => l.fsAnswer)?.fsAnswer).toMatchObject({ error: { code: -32601 } });
    expect(io.events.filter((e) => e.type === "status")).toEqual([{ type: "status", text: "Run the tests" }]);
    expect(io.steps()).toEqual([
      { type: "step", id: "call_1", title: "npm test", kind: "execute", status: "running" },
      { type: "step", id: "call_1", title: "npm test", kind: "execute", status: "succeeded", detail: "3 passed" },
    ]);
    expect(result).toMatchObject({ status: "succeeded", reply: "Tests pass." });
  });

  test("denied picks reject_once", async () => {
    const io = fakeIO(() => ({ decision: "deny" }));
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, env: fakeEnv(opencode, { FAKE_SCENARIO: "permission", FAKE_RECORD: record.file }) }, io.io);
    expect(record.lines().find((l) => l.permissionOutcome)?.permissionOutcome).toEqual({ outcome: "selected", optionId: "reject" });
    expect(io.steps().at(-1)).toMatchObject({ status: "failed", detail: "Rejected" });
    expect(result.reply).toBe("Not allowed.");
  });

  test("a session continues with session/load; its replayed history isn't part of the reply", async () => {
    const io = fakeIO();
    const result = await adapter.runTurn({ turn: turn({ resumeSessionId: "ses_old" }), folder: folder.dir, env: fakeEnv(opencode, { FAKE_SCENARIO: "text", FAKE_RECORD: record.file }) }, io.io);
    expect(received("session/load")[0]?.params).toEqual({ sessionId: "ses_old", cwd: folder.dir, mcpServers: [] });
    expect(received("session/new")).toEqual([]);
    expect(io.text()).toBe("Hello from ACP");
    expect(result).toMatchObject({ status: "succeeded", sessionId: "ses_old" });
  });

  test("a session that's gone, or an agent that can't load sessions, is flagged for a fresh start", async () => {
    const gone = await adapter.runTurn({ turn: turn({ resumeSessionId: "gone" }), folder: folder.dir, env: fakeEnv(opencode, { FAKE_SCENARIO: "text" }) }, fakeIO().io);
    expect(gone).toMatchObject({ status: "failed", resumeFailed: true });
    const cannot = await adapter.runTurn({ turn: turn({ resumeSessionId: "ses_old" }), folder: folder.dir, env: fakeEnv(opencode, { FAKE_SCENARIO: "text", FAKE_ACP_LOAD: "no" }) }, fakeIO().io);
    expect(cannot).toMatchObject({ status: "failed", resumeFailed: true });
  });

  test("an error from session/prompt fails the turn", async () => {
    const result = await adapter.runTurn({ turn: turn(), folder: folder.dir, env: fakeEnv(opencode, { FAKE_SCENARIO: "fail" }) }, fakeIO().io);
    expect(result).toMatchObject({ status: "failed", error: "OpenCode: The model failed" });
  });

  test("stopping sends session/cancel and ends the turn as cancelled", async () => {
    const io = fakeIO();
    const running = adapter.runTurn({ turn: turn(), folder: folder.dir, env: fakeEnv(opencode, { FAKE_SCENARIO: "hang", FAKE_RECORD: record.file }) }, io.io);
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
    const running = adapter.runTurn({ turn: turn(), folder: folder.dir, env: fakeEnv(opencode, { FAKE_SCENARIO: "hang-permission", FAKE_RECORD: record.file }) }, io.io);
    await expect.poll(() => asked).toBe(true);
    io.abort();
    expect(await running).toMatchObject({ status: "cancelled" });
    await expect.poll(() => record.lines().find((l) => l.permissionOutcome)?.permissionOutcome).toEqual({ outcome: "cancelled" });
  });
});
