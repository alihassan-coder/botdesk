import { expect, test } from "@playwright/test";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { AgentAdapter } from "../../src/local-agents/agents/adapter";
import { Browsers } from "../../src/local-agents/browser/browsers";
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

function localAgents(detect: () => Promise<DetectedAgent>, browsers?: Browsers): LocalAgents {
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
    browsers,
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

test("the page hears on which sites the bots' browsers ask before they send, and can stop that for one", async () => {
  const profiles = join(folder.dir, "bots-browsers");
  const open = (site: string) => ({ why: "no", sites: [site], until: Date.now() + 60_000, alike: "" });
  mkdirSync(join(profiles, "nova"), { recursive: true });
  writeFileSync(join(profiles, "nova", "BotDesk held sites.json"), JSON.stringify({ salt: "c2FsdA==", refused: { one: open("example.com"), two: open("example.org") }, beats: {} }));
  const la = localAgents(async () => ready, new Browsers({ folder: profiles, program: () => null }));
  expect(la.state().asksOn).toEqual(["example.com", "example.org"]);
  expect(la.stopAsking({ site: "example.com" }).asksOn).toEqual(["example.com", "example.org"]); // no site's name
  expect(la.stopAsking("example.com").asksOn).toEqual(["example.org"]);
});

test("a bot's sign-ins stay only with the linked computer they belong to, also when the app wasn't there to forget them", async () => {
  const profiles = join(folder.dir, "bots-browsers");
  const cookies = join(profiles, "nova", "Cookies");
  const signedIn = (whose?: string) => {
    mkdirSync(join(profiles, "nova"), { recursive: true });
    writeFileSync(cookies, "who=ali");
    if (whose) writeFileSync(join(profiles, "whose.json"), JSON.stringify({ desktopId: whose }));
  };
  const app = () => localAgents(async () => ready, new Browsers({ folder: profiles, program: () => null }));
  const link = (la: LocalAgents, desktopId: string) => la.linkTo({ desktopId, token: TOKEN, apiOrigin: server.url }, server.url);

  signedIn("desk-1");
  const la = app();
  await link(la, "desk-1");
  expect(existsSync(cookies)).toBe(true);
  await la.unlink();
  expect(la.state().browserKept).toBe(false);

  signedIn("desk-1"); // unlinked elsewhere, or in a way the app didn't see
  await link(la, "desk-2");
  expect(existsSync(cookies)).toBe(false);
  signedIn("desk-2");
  await link(la, "desk-3");
  expect(existsSync(cookies)).toBe(false);
  await la.stop();

  signedIn(); // what couldn't be cleared has no name any more
  await link(app(), "desk-3");
  expect(existsSync(cookies)).toBe(false);
  await agents!.unlink();

  signedIn("desk-3");
  await app().start(); // nobody's computer now
  expect(existsSync(cookies)).toBe(false);
});
