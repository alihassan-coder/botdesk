import { expect, test } from "@playwright/test";
import { join } from "node:path";
import type { AgentAdapter } from "../../src/local-agents/agents/adapter";
import { LinkStore } from "../../src/local-agents/link-store";
import { LocalAgents } from "../../src/local-agents/local-agents";
import { FolderSettings } from "../../src/local-agents/settings-store";
import type { AgentId, DetectedAgent } from "../../src/local-agents/types";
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
  models: [{ id: "default", name: "Default" }],
};

let server: FakeDesktopServer;
let folder: ReturnType<typeof tempFolder>;
let agents: LocalAgents | null = null;
/** What the app told the computer about sleeping. */
let awake: boolean[] = [];

test.beforeEach(async () => {
  server = await new FakeDesktopServer().start();
  folder = tempFolder();
  awake = [];
});
test.afterEach(async () => {
  await agents?.stop();
  agents = null;
  await server.stop();
  folder.remove();
});

function localAgents(detect: () => Promise<DetectedAgent>): LocalAgents {
  const adapter: AgentAdapter = { id: "claude-code", name: "Claude Code", detect, runTurn: async () => ({ status: "succeeded", reply: "ok" }) };
  const noKeychain = { isAvailable: async () => false, encrypt: async () => Buffer.alloc(0), decrypt: async () => ({ text: "", reEncrypt: false }) };
  agents = new LocalAgents({
    platform: "win32",
    appVersion: "0.2.0",
    computerName: "Test PC",
    env: { ...fakeEnv({}), stopAll: async () => undefined },
    adapters: new Map<AgentId, AgentAdapter>([["claude-code", adapter]]),
    links: new LinkStore(join(folder.dir, "link.json"), noKeychain),
    folders: new FolderSettings(join(folder.dir, "settings.json"), folder.dir),
    fetch,
    pickFolder: async () => null,
    openPath: async () => undefined,
    keepAwake: (on) => awake.push(on),
    runnerTiming: { pollWaitSeconds: 1, batchMs: 20, backoffMinMs: 50, backoffMaxMs: 200 },
  });
  return agents;
}

test("after a stop that didn't end in quitting (an update that couldn't install), turns are taken again", async () => {
  const la = localAgents(async () => ready);
  await la.linkTo({ desktopId: "desk-1", token: TOKEN, apiOrigin: server.url }, server.url);
  server.addTurn(localTurn({ id: "a-1" }));
  await expect.poll(() => server.finished.get("a-1"), { timeout: 10_000 }).toMatchObject({ status: "succeeded" });
  await expect.poll(() => awake).toEqual([true, false]); // kept from sleeping only while the turn worked

  await la.stop();
  la.resume();
  // Queued once the new runner asks: a turn queued while the old one's poll is still closing could go to it.
  const calls = server.nextCalls;
  await expect.poll(() => server.nextCalls).toBeGreaterThan(calls);
  server.addTurn(localTurn({ id: "a-2" }));
  await expect.poll(() => server.finished.get("a-2"), { timeout: 10_000 }).toMatchObject({ status: "succeeded" });
  expect(la.state()).toMatchObject({ linked: true, connection: "online" });
});

test("a ready agent stays ready through one failed re-check, not two", async () => {
  let next: DetectedAgent = ready;
  const la = localAgents(async () => next);
  await la.detect();
  next = { ...ready, status: "error", detail: "The check took too long.", models: [] };
  expect((await la.detect()).agents[0]).toMatchObject({ status: "ready" });
  expect((await la.detect()).agents[0]).toMatchObject({ status: "error", detail: "The check took too long." });
  next = ready;
  expect((await la.detect()).agents[0]).toMatchObject({ status: "ready" });
  next = { ...ready, status: "signed_out", detail: "Not signed in.", models: [] };
  expect((await la.detect()).agents[0]).toMatchObject({ status: "signed_out" }); // only errors get the benefit of the doubt
});
