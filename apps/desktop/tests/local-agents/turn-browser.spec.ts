import { expect, test } from "@playwright/test";
import { join } from "node:path";
import type { AgentAdapter, TurnIO, TurnResult } from "../../src/local-agents/agents/adapter";
import { Browsers } from "../../src/local-agents/browser/browsers";
import { Runner } from "../../src/local-agents/runner";
import { createDesktopApi } from "../../src/local-agents/server-api";
import type { AgentId, DetectedAgent } from "../../src/local-agents/types";
import { FakeDesktopServer, TOKEN } from "./fake-server";
import { fakeEnv, localTurn, tempFolder } from "./helpers";

/* The bots' browser as part of a turn (ADR 0058): what the server is asked, and what a wait does to the calls after it. */

const ready: DetectedAgent = { id: "claude-code", name: "Claude Code", version: "2.1.347", status: "ready", detail: null, signInCommand: "claude", usesApiKey: false, models: [{ id: "default", name: "Default" }] };
const SITE = "https://shop.example.com/";

let server: FakeDesktopServer;
let folder: ReturnType<typeof tempFolder>;
let runner: Runner | null = null;

test.beforeEach(async () => {
  server = await new FakeDesktopServer().start();
  server.tools = { tools: [], instructions: "", browser: true };
  folder = tempFolder();
});
test.afterEach(async () => {
  await runner?.stop("unlinked");
  runner = null;
  await server.stop();
  folder.remove();
});

/** An agent that does `work` in each turn, with a session the server can give back. */
function startRunner(browsers: Pick<Browsers, "available" | "call">, work: (io: TurnIO, turnId: string) => Promise<string>): Runner {
  const adapter: AgentAdapter = {
    id: "claude-code",
    name: "Claude Code",
    detect: async () => ready,
    runTurn: ({ turn }, io) =>
      new Promise<TurnResult>((resolve) => {
        io.signal.addEventListener("abort", () => resolve({ status: "cancelled", reply: "" }), { once: true });
        io.emit({ type: "session", id: "sess-1" });
        void work(io, turn.id).then((reply) => resolve({ status: "succeeded", reply }));
      }),
  };
  runner = new Runner({
    api: createDesktopApi({ link: { desktopId: "desk-1", token: TOKEN, apiOrigin: server.url }, fetch }),
    token: TOKEN,
    adapters: new Map<AgentId, AgentAdapter>([["claude-code", adapter]]),
    env: fakeEnv({}),
    appVersion: "0.5.0",
    agents: () => [ready],
    folderFor: async () => folder.dir,
    browsers,
    onChange: () => undefined,
    onUnauthorized: () => undefined,
    random: () => 1,
    timing: { pollWaitSeconds: 1, permissionWaitSeconds: 1, batchMs: 20, heartbeatMs: 10_000, backoffMinMs: 50, backoffMaxMs: 200, stopGraceMs: 3_000 },
  });
  runner.start();
  return runner;
}

const makes = async (io: TurnIO, callId: string, name: string, args: Record<string, unknown> = {}) =>
  (await io.tools!.call({ callId, name: `browser__${name}`, arguments: args }, { withdrawn: new AbortController().signal, waiting: () => undefined })).text;
const finished = (turnId: string) => expect.poll(() => server.finished.get(turnId), { timeout: 15_000 });

test("a question that waits for hours doesn't hold up the browser: the chat's next call is made", async () => {
  // A computer whose browser won't start: what's asked and what comes back is all that counts here.
  const browsers = new Browsers({ folder: join(folder.dir, "profiles"), program: () => join(folder.dir, "no-chrome") });
  let answered = false;
  server.permission = () => (answered ? { decision: "allow", approvalId: "appr-1", message: null } : { decision: "pending", approvalId: "appr-1", message: null, park: true });
  const r = startRunner(browsers, (io, turnId) => makes(io, `call-${turnId}`, turnId === "next" ? "read" : "open", { url: SITE }));

  server.addTurn(localTurn({ id: "t-1" }));
  await expect.poll(() => server.events("t-1").at(-1), { timeout: 10_000 }).toEqual({ type: "parked" });
  expect(server.withdrawn.size).toBe(0); // the person can still answer
  await expect.poll(() => r.activeTurns()).toEqual([]);
  const polls = server.nextCalls;
  await expect.poll(() => server.nextCalls).toBeGreaterThan(polls); // it asks for the next turn anew

  server.addTurn(localTurn({ id: "next" }));
  await finished("next").toMatchObject({ status: "succeeded", reply: expect.stringContaining("No page is open") });

  // Answered hours later, the turn comes back and makes the call again.
  answered = true;
  server.addTurn(localTurn({ id: "t-1", continues: true, resumeSessionId: "sess-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded", reply: expect.stringContaining("couldn't be started") });
});
