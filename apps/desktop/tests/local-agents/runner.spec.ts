import { expect, test } from "@playwright/test";
import type { AgentAdapter, TurnInput, TurnIO, TurnResult } from "../../src/local-agents/agents/adapter";
import { createClaudeCodeAdapter } from "../../src/local-agents/agents/claude-code";
import { Runner, type RunnerOptions } from "../../src/local-agents/runner";
import { createDesktopApi } from "../../src/local-agents/server-api";
import type { AgentId, DetectedAgent, LocalTurn } from "../../src/local-agents/types";
import { FakeDesktopServer, TOKEN } from "./fake-server";
import { fakeEnv, localTurn, tempFolder } from "./helpers";

const ready: DetectedAgent = {
  id: "claude-code",
  name: "Claude Code",
  version: "2.1.347",
  status: "ready",
  detail: null,
  signInCommand: "claude",
  usesApiKey: false,
  models: [
    { id: "default", name: "Default" },
    { id: "sonnet", name: "Sonnet" },
  ],
};

/** An adapter whose turn is the given function. */
function scripted(run: (input: TurnInput, io: TurnIO) => Promise<TurnResult>): AgentAdapter {
  return { id: "claude-code", name: "Claude Code", detect: async () => ready, runTurn: run };
}

/** Resolves when the turn is stopped. */
const untilStopped = (io: TurnIO) => new Promise<void>((resolve) => (io.signal.aborted ? resolve() : io.signal.addEventListener("abort", () => resolve(), { once: true })));

let server: FakeDesktopServer;
let folder: ReturnType<typeof tempFolder>;
let runner: Runner | null = null;
let unauthorized = 0;

test.beforeEach(async () => {
  server = await new FakeDesktopServer().start();
  folder = tempFolder();
  unauthorized = 0;
});
test.afterEach(async () => {
  await runner?.stop("unlinked");
  runner = null;
  await server.stop();
  folder.remove();
});

function startRunner(adapter: AgentAdapter, extra: Partial<RunnerOptions> = {}): Runner {
  runner = new Runner({
    api: createDesktopApi({ link: { desktopId: "desk-1", token: TOKEN, apiOrigin: server.url }, fetch }),
    adapters: new Map<AgentId, AgentAdapter>([["claude-code", adapter]]),
    env: fakeEnv({}),
    appVersion: "0.2.0",
    agents: () => [ready],
    folderFor: async () => folder.dir,
    onChange: () => undefined,
    onUnauthorized: () => unauthorized++,
    timing: { pollWaitSeconds: 1, permissionWaitSeconds: 1, batchMs: 20, heartbeatMs: 10_000, backoffMinMs: 50, backoffMaxMs: 200, stopGraceMs: 3_000 },
    random: () => 1,
    ...extra,
  });
  runner.start();
  return runner;
}

test("reports the agents, takes a turn, streams it, relays a question until decided, and finishes", async () => {
  const turn = localTurn({ id: "t-1", model: "sonnet" });
  startRunner(
    scripted(async (_input, io) => {
      io.emit({ type: "text", text: "Hel" });
      io.emit({ type: "text", text: "lo" });
      io.emit({ type: "step", id: "toolu_1", title: "Run npm test", kind: "execute", status: "running" });
      const decision = await io.askPermission({ requestId: "toolu_1", tool: "Bash", kind: "execute", title: "Run a command", summary: "npm test", input: { command: "npm test" } });
      io.emit({ type: "step", id: "toolu_1", title: "Run npm test", kind: "execute", status: decision.decision === "allow" ? "succeeded" : "failed" });
      io.emit({ type: "text", text: " world" });
      return { status: "succeeded", reply: "Hello world", sessionId: "sess-9", usage: { inputTokens: 10, outputTokens: 4 } };
    }),
  );
  server.addTurn(turn);
  await expect.poll(() => server.finished.get("t-1"), { timeout: 15_000 }).toBeTruthy();

  expect(server.reports[0]).toEqual({ appVersion: "0.2.0", agents: [ready] });
  expect(server.batches.get("t-1")?.[0]).toEqual([
    { type: "text", text: "Hello" },
    { type: "step", id: "toolu_1", title: "Run npm test", kind: "execute", status: "running" },
  ]);
  expect(server.events("t-1")).toContainEqual({ type: "step", id: "toolu_1", title: "Run npm test", kind: "execute", status: "succeeded" });
  const asks = server.asks.get("t-1") ?? [];
  expect(asks).toHaveLength(3); // pending, pending, allow
  expect(asks.every((a) => a.ask.requestId === "toolu_1" && a.wait === 1)).toBe(true);
  expect(server.finished.get("t-1")).toEqual({ status: "succeeded", reply: "Hello world", error: null, sessionId: "sess-9", usage: { inputTokens: 10, outputTokens: 4 } });
  expect(server.authHeaders.every((h) => h === `Bearer ${TOKEN}`)).toBe(true);
  expect(server.urls.some((u) => u.includes(TOKEN))).toBe(false);
});

test("a model this computer doesn't have fails the turn without starting the agent", async () => {
  let started = false;
  startRunner(
    scripted(async () => {
      started = true;
      return { status: "succeeded", reply: "" };
    }),
  );
  server.addTurn(localTurn({ id: "t-2", model: "opus" }));
  await expect.poll(() => server.finished.get("t-2")).toMatchObject({ status: "failed", error: expect.stringMatching(/isn't one of Claude Code's models/) });
  expect(started).toBe(false);
});

test("the server stops the turn: the agent is cancelled and the turn finishes cancelled", async () => {
  server.stopping.add("t-3");
  let sawStop = false;
  startRunner(
    scripted(async (_input, io) => {
      io.emit({ type: "text", text: "Working" });
      await untilStopped(io);
      sawStop = true;
      return { status: "cancelled", reply: "Working" };
    }),
  );
  server.addTurn(localTurn({ id: "t-3" }));
  await expect.poll(() => server.finished.get("t-3")).toMatchObject({ status: "cancelled", reply: "Working" });
  expect(sawStop).toBe(true);
});

test("a turn that's no longer working (409) stops the agent and isn't finished", async () => {
  server.gone.add("t-4");
  let sawStop = false;
  startRunner(
    scripted(async (_input, io) => {
      io.emit({ type: "text", text: "x" });
      await untilStopped(io);
      sawStop = true;
      return { status: "cancelled", reply: "" };
    }),
  );
  server.addTurn(localTurn({ id: "t-4" }));
  await expect.poll(() => sawStop).toBe(true);
  await new Promise((resolve) => setTimeout(resolve, 300));
  expect(server.finished.has("t-4")).toBe(false);
});

test("a refused token (401) forgets the link: the loop stops", async () => {
  server.unauthorized = true;
  startRunner(scripted(async () => ({ status: "succeeded", reply: "" })));
  await expect.poll(() => unauthorized).toBe(1);
  const calls = server.urls.length;
  await new Promise((resolve) => setTimeout(resolve, 400));
  expect(server.urls.length).toBe(calls);
});

test("at most two turns run at once", async () => {
  const release: (() => void)[] = [];
  startRunner(scripted(() => new Promise((resolve) => release.push(() => resolve({ status: "succeeded", reply: "ok" })))));
  for (const id of ["t-5", "t-6", "t-7"]) server.addTurn(localTurn({ id }));
  await expect.poll(() => server.taken.length).toBe(2);
  await new Promise((resolve) => setTimeout(resolve, 1_500));
  expect(server.taken).toEqual(["t-5", "t-6"]);
  expect(runner!.activeTurns().map((t) => t.id)).toEqual(["t-5", "t-6"]);
  release.shift()!();
  await expect.poll(() => server.taken.length).toBe(3);
  for (const done of release) done();
  await expect.poll(() => server.finished.size, { timeout: 10_000 }).toBe(3);
});

test("a quiet turn still sends an empty batch now and then", async () => {
  startRunner(
    scripted(async () => {
      await new Promise((resolve) => setTimeout(resolve, 700));
      return { status: "succeeded", reply: "done" };
    }),
    { timing: { pollWaitSeconds: 1, batchMs: 20, heartbeatMs: 150, backoffMinMs: 50, backoffMaxMs: 200, stopGraceMs: 3_000 } },
  );
  server.addTurn(localTurn({ id: "t-8" }));
  await expect.poll(() => server.finished.get("t-8")).toBeTruthy();
  expect((server.batches.get("t-8") ?? []).filter((b) => b.length === 0).length).toBeGreaterThanOrEqual(2);
});

test("network trouble backs off, then the runner is online again and takes the turn", async () => {
  server.failNext = 2;
  const connections: string[] = [];
  const r = startRunner(
    scripted(async () => ({ status: "succeeded", reply: "ok" })),
    { onChange: () => connections.push(r.connection) },
  );
  server.addTurn(localTurn({ id: "t-9" }));
  await expect.poll(() => server.finished.get("t-9")).toBeTruthy();
  expect(connections).toContain("offline");
  expect(r.connection).toBe("online");
});

test("a turn past its time limit is stopped and fails with a sentence", async () => {
  startRunner(
    scripted(async (_input, io) => {
      await untilStopped(io);
      return { status: "cancelled", reply: "" };
    }),
  );
  server.addTurn(localTurn({ id: "t-10", maxSeconds: 1 }));
  await expect.poll(() => server.finished.get("t-10"), { timeout: 10_000 }).toMatchObject({ status: "failed", error: "Stopped after 1 second, the time limit for a turn." });
});

test("a session that's gone is tried once more without it", async () => {
  const resumes: (string | null)[] = [];
  startRunner(
    scripted(async ({ turn }) => {
      resumes.push(turn.resumeSessionId);
      return turn.resumeSessionId ? { status: "failed", reply: "", error: "gone", resumeFailed: true } : { status: "succeeded", reply: "fresh", sessionId: "sess-new" };
    }),
  );
  server.addTurn(localTurn({ id: "t-11", resumeSessionId: "sess-old" }));
  await expect.poll(() => server.finished.get("t-11")).toMatchObject({ status: "succeeded", sessionId: "sess-new" });
  expect(resumes).toEqual(["sess-old", null]);
});

test("quitting the app stops a running turn and finishes it as failed", async () => {
  let started = false;
  const r = startRunner(
    scripted(async (_input, io) => {
      started = true;
      await untilStopped(io);
      return { status: "cancelled", reply: "partial" };
    }),
  );
  server.addTurn(localTurn({ id: "t-12" }));
  await expect.poll(() => started).toBe(true);
  await r.stop("quit");
  expect(server.finished.get("t-12")).toMatchObject({ status: "failed", error: "The BotDesk app was closed on this computer.", reply: "partial" });
});

test("end to end with Claude Code: its permission question becomes the server's, and the answer goes back", async () => {
  server.permission = (_ask, call) => (call < 2 ? { decision: "pending", approvalId: "appr-1", message: null } : { decision: "deny", approvalId: "appr-1", message: "Denied by Ali" });
  runner = new Runner({
    api: createDesktopApi({ link: { desktopId: "desk-1", token: TOKEN, apiOrigin: server.url }, fetch }),
    adapters: new Map<AgentId, AgentAdapter>([["claude-code", createClaudeCodeAdapter()]]),
    env: fakeEnv({ claude: { path: "/fake/bin/claude", fixture: "fake-claude.js" } }, { FAKE_SCENARIO: "tool" }),
    appVersion: "0.2.0",
    agents: () => [ready],
    folderFor: async () => folder.dir,
    onChange: () => undefined,
    onUnauthorized: () => unauthorized++,
    timing: { pollWaitSeconds: 1, permissionWaitSeconds: 1, batchMs: 20, backoffMinMs: 50, backoffMaxMs: 200 },
  });
  runner.start();
  server.addTurn(localTurn({ id: "t-13" }) as LocalTurn);
  await expect.poll(() => server.finished.get("t-13"), { timeout: 20_000 }).toMatchObject({ status: "succeeded", reply: "I wasn't allowed to run the tests.", sessionId: "sess-1" });
  expect(server.asks.get("t-13")?.[0].ask).toMatchObject({ requestId: "toolu_1", tool: "Bash", kind: "execute", summary: "npm test" });
  expect(server.events("t-13")).toContainEqual(expect.objectContaining({ type: "step", id: "toolu_1", status: "failed", detail: "Denied by Ali" }));
});
