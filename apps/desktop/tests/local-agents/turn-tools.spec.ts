import { expect, test } from "@playwright/test";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { AgentAdapter } from "../../src/local-agents/agents/adapter";
import { createAgentAdapters } from "../../src/local-agents/agents/registry";
import { Runner } from "../../src/local-agents/runner";
import { createDesktopApi } from "../../src/local-agents/server-api";
import type { Browsers } from "../../src/local-agents/browser/browsers";
import type { AgentId, DetectedAgent, LocalTurn } from "../../src/local-agents/types";
import { FakeDesktopServer, TOKEN } from "./fake-server";
import { FILE_TOOLS, fakeEnv, localTurn, QUICK, READ_CALENDAR, recorder, SEND_EMAIL, tempFolder } from "./helpers";

/*
 * The bot's tools in a whole local turn: the fake Claude Code, Codex and Copilot call them through the
 * app's MCP server, and the fake BotDesk server decides.
 */

const agent = (id: AgentId, name: string, version: string): DetectedAgent => ({ id, name, version, status: "ready", detail: null, signInCommand: id, usesApiKey: false, models: [{ id: "default", name: "Default" }] });
const AGENTS = [agent("claude-code", "Claude Code", "2.1.347"), agent("codex", "Codex", "0.159.2"), agent("copilot", "Copilot CLI", "1.0.122"), agent("opencode", "OpenCode", "2.0.18")];

let server: FakeDesktopServer;
let folder: ReturnType<typeof tempFolder>;
let record: ReturnType<typeof recorder>;
let runner: Runner | null = null;

test.beforeEach(async () => {
  server = await new FakeDesktopServer().start();
  server.tools = { tools: [SEND_EMAIL, READ_CALENDAR], instructions: "You also have BotDesk's tools." };
  folder = tempFolder();
  record = recorder();
});
test.afterEach(async ({}, info) => {
  // Why a turn ended as it did: the comparison above it only shows what it looked for.
  if (info.status !== info.expectedStatus) console.log(`Turns: ${JSON.stringify([...server.finished])}\nThe agent: ${JSON.stringify(record.lines())}`);
  await runner?.stop("unlinked");
  runner = null;
  await server.stop();
  folder.remove();
  record.remove();
});

interface FakeCall {
  name: string;
  arguments?: Record<string, unknown>;
  cancelAfterMs?: number;
}

function startRunner(calls: FakeCall[], env: Record<string, string> = {}, adapters: Map<AgentId, AgentAdapter> = createAgentAdapters({ timeouts: QUICK }), browsers?: Pick<Browsers, "available" | "call">) {
  runner = new Runner({
    api: createDesktopApi({ link: { desktopId: "desk-1", token: TOKEN, apiOrigin: server.url }, fetch }), token: TOKEN,
    adapters,
    env: fakeEnv(
      {
        claude: { path: "/fake/bin/claude", fixture: "fake-claude.js" },
        codex: { path: "/fake/bin/codex", fixture: "fake-codex.js" },
        copilot: { path: "/fake/bin/copilot", fixture: "fake-acp.js" },
        opencode: { path: "/fake/bin/opencode", fixture: "fake-acp.js" },
      },
      { FAKE_SCENARIO: "tools", FAKE_RECORD: record.file, FAKE_TOOL_CALLS: JSON.stringify(calls), ...env },
    ),
    appVersion: "0.2.1",
    agents: () => AGENTS,
    folderFor: async () => folder.dir,
    browsers,
    onChange: () => undefined,
    onUnauthorized: () => undefined,
    timing: { pollWaitSeconds: 1, permissionWaitSeconds: 1, batchMs: 20, heartbeatMs: 500, backoffMinMs: 20, backoffMaxMs: 40, stopGraceMs: 3_000, permissionErrorsMax: 3 },
    random: () => 1,
  });
  runner.start();
}

const finished = (turnId: string) => expect.poll(() => server.finished.get(turnId), { timeout: 20_000 });
const EMAIL: FakeCall = { name: "gmail__send_email", arguments: { to: "sara@example.com" } };

for (const id of ["claude-code", "codex", "copilot", "opencode"] as const) {
  test(`${id}: a tool that needs approval waits for the person, then its result goes back to the agent`, async () => {
    server.toolCall = (_call, times) => (times < 3 ? { status: "pending", waitingFor: "approval" } : { status: "done", text: "Sent to Sara.", isError: false });
    startRunner([EMAIL]);
    server.addTurn(localTurn({ id: "t-1", agent: id }));
    await finished("t-1").toMatchObject({ status: "succeeded", reply: "Sent to Sara." });

    const asks = server.toolCalls.get("t-1")!;
    expect(asks).toHaveLength(3);
    expect(asks[0]).toEqual({ call: { callId: expect.any(String), name: "gmail__send_email", arguments: { to: "sara@example.com" } }, wait: 1 });
    expect(new Set(asks.map((ask) => ask.call.callId)).size).toBe(1); // one call, asked about three times
    expect(server.withdrawnCalls.size).toBe(0);
    expect(server.asks.size).toBe(0); // no second question
    expect(server.events("t-1").filter((event) => event.type === "step")).toEqual([]); // no second line
  });
}

test("what the agent said before a call is in the chat before the call", async () => {
  let before = "";
  server.toolCall = (_call, _times, turnId) => {
    before = server.events(turnId).map((event) => (event.type === "text" ? event.text : "")).join("");
    return { status: "done", text: "Sent.", isError: false };
  };
  startRunner([EMAIL]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toBeTruthy();
  expect(before).toBe("On it.");
});

test("a call the agent cancels is withdrawn, and the turn goes on", async () => {
  server.toolCall = (call) => (call.name === "gmail__send_email" ? { status: "pending", waitingFor: "approval" } : { status: "done", text: "Standup at 10.", isError: false });
  startRunner([{ ...EMAIL, cancelAfterMs: 400 }, { name: "calendar__list_events" }]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded", reply: "Standup at 10." });
  const [first] = server.toolCalls.get("t-1")!;
  expect(server.withdrawnCalls.get("t-1")).toEqual([first.call.callId]);
});

for (const id of ["claude-code", "codex", "copilot", "opencode"] as const) {
  test(`${id}: gets a file people attached, and sends one it made, with no question and no step of its own`, async () => {
    const made = Buffer.from([0x50, 0x4b, 0, 0xff, 0x0a]);
    server.tools!.fileTools = FILE_TOOLS;
    server.files.set("plan.pdf", Buffer.from([0x25, 0x50, 0, 0xfe]));
    writeFileSync(join(folder.dir, "march.xlsx"), made);
    startRunner([{ name: "files__fetch", arguments: { path: "plan.pdf" } }, { name: "files__send", arguments: { path: "march.xlsx" } }]);
    server.addTurn(localTurn({ id: "t-1", agent: id }));
    await finished("t-1").toMatchObject({ status: "succeeded", reply: "march.xlsx is in the chat." });

    expect([...readFileSync(join(folder.dir, "from-botdesk", "plan.pdf"))]).toEqual([0x25, 0x50, 0, 0xfe]);
    expect(server.sentFiles).toEqual([{ callId: expect.any(String), path: "march.xlsx", data: made }]);
    expect(server.toolCalls.size).toBe(0); // not as ordinary calls
    expect(server.asks.size).toBe(0);
    expect(server.events("t-1").filter((event) => event.type === "step")).toEqual([]);
  });
}

test("a file that may not leave the computer never reaches the server, and the agent hears why", async () => {
  server.tools!.fileTools = FILE_TOOLS;
  writeFileSync(join(folder.dir, ".env"), "KEY=1");
  startRunner([{ name: "files__send", arguments: { path: ".env" } }]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ reply: expect.stringContaining("BotDesk doesn't send it") });
  expect(server.sentFiles).toEqual([]);
});

test("a server in trouble gets the same file again; one that finds it too big says so once", async () => {
  server.tools!.fileTools = FILE_TOOLS;
  writeFileSync(join(folder.dir, "march.xlsx"), "sheet");
  server.sendFile = (path, times) => (times === 1 ? { status: 503, detail: "Busy" } : { status: "done", text: `${path} is in the chat.`, isError: false });
  startRunner([{ name: "files__send", arguments: { path: "march.xlsx" } }]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ reply: "march.xlsx is in the chat." });
  expect(new Set(server.sentFiles.map((file) => file.callId)).size).toBe(1);

  server.sendFile = () => ({ status: 413, detail: "Request Entity Too Large" });
  server.addTurn(localTurn({ id: "t-2" }));
  await finished("t-2").toMatchObject({ reply: "That file is too big for this BotDesk server." });
  expect(server.sentFiles).toHaveLength(3);
});

test("a file that isn't there makes no copy", async () => {
  server.tools!.fileTools = FILE_TOOLS;
  startRunner([{ name: "files__fetch", arguments: { path: "nothing.pdf" } }]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ reply: "There's no file called that in your folder." });
  expect(existsSync(join(folder.dir, "from-botdesk"))).toBe(false);
});

const RECORD = "[BotDesk] Already done in this turn, don't repeat: gmail__send_email to sara@example.com: succeeded.";

/** The prompts an agent got, and the calls it made, in order. */
const heard = () =>
  record.lines().flatMap((line): string[] => {
    const received = line.received as { method?: string; params?: { prompt?: { text: string }[]; input?: { text: string }[] } } | undefined;
    const prompt = line.prompt ?? received?.params?.prompt?.[0].text ?? (received?.method === "turn/start" ? received.params?.input?.[0].text : undefined);
    if (typeof prompt === "string") return [`prompt: ${prompt.includes(RECORD) ? "with the record" : "the request"}`];
    return line.toolCall ? [`answer: ${String(line.text)}`] : [];
  });

for (const id of ["claude-code", "codex", "opencode"] as const) {
  test(`${id}: the app is closed in the middle of a turn that had used a tool; after the restart it reads the record before it acts`, async () => {
    server.toolCall = (call) => (call.name === "gmail__send_email" ? { status: "done", text: "Sent.", isError: false } : { status: "pending", waitingFor: "approval" });
    startRunner([EMAIL, { name: "calendar__list_events" }]);
    server.addTurn(localTurn({ id: "t-1", agent: id }));
    await expect.poll(() => server.toolCalls.get("t-1")?.at(-1)?.call.name, { timeout: 20_000 }).toBe("calendar__list_events");
    await runner!.stop("quit");
    expect(server.finished.has("t-1")).toBe(false);
    expect(server.withdrawnCalls.size).toBe(0);
    const session = server.events("t-1").find((event) => event.type === "session")!;
    expect(heard()).toEqual(["prompt: the request", "answer: Sent."]); // no made-up answer for the call that waited

    server.toolCall = () => ({ status: "done", text: "Standup at 10.", isError: false });
    startRunner([{ name: "calendar__list_events" }]);
    server.addTurn(localTurn({ id: "t-1", agent: id, continues: true, resumeSessionId: session.type === "session" ? session.id : null, prompt: `${RECORD}\n\nCarry on.` }));
    await finished("t-1").toMatchObject({ status: "succeeded", reply: "Standup at 10.", sessionId: session.type === "session" ? session.id : "" });
    expect(heard().slice(2)).toEqual(["prompt: with the record", "answer: Standup at 10."]);
  });

  test(`${id}: a long approval ends the agent's process, and the turn is taken again once it's decided`, async () => {
    server.toolCall = () => ({ status: "pending", waitingFor: "approval", park: true });
    startRunner([EMAIL]);
    server.addTurn(localTurn({ id: "t-1", agent: id }));
    await expect.poll(() => server.events("t-1").at(-1), { timeout: 20_000 }).toEqual({ type: "parked" });
    await expect.poll(() => runner!.activeTurns().length).toBe(0);
    expect(server.finished.has("t-1")).toBe(false);
    expect(server.withdrawnCalls.size).toBe(0); // the person can still decide
    expect(heard()).toEqual(["prompt: the request"]);
  });
}

test("stopping the turn while a call waits ends the agent, and the call isn't asked about again", async () => {
  server.toolCall = () => ({ status: "pending", waitingFor: "approval" });
  startRunner([EMAIL]);
  server.addTurn(localTurn({ id: "t-1" }));
  await expect.poll(() => server.toolCalls.get("t-1")?.length ?? 0, { timeout: 15_000 }).toBeGreaterThan(0);
  server.stopping.add("t-1"); // the next events, here the empty heartbeat, bring the stop
  await finished("t-1").toMatchObject({ status: "cancelled" });
  const asked = server.toolCalls.get("t-1")!.length;
  await new Promise((resolve) => setTimeout(resolve, 1_500));
  expect(server.toolCalls.get("t-1")).toHaveLength(asked);
});

test("a call to a turn that's over on the server stops the agent", async () => {
  server.toolCall = (_call, _times, turnId) => {
    server.gone.add(turnId);
    return { status: 409, detail: "This turn isn't working any more." };
  };
  startRunner([EMAIL]);
  server.addTurn(localTurn({ id: "t-1" }));
  await expect.poll(() => server.toolCalls.get("t-1")?.length, { timeout: 15_000 }).toBe(1);
  await expect.poll(() => runner!.activeTurns().length).toBe(0);
  expect(server.finished.has("t-1")).toBe(false);
});

const LEFT = "You aren't in this bot's organization any more, so it can't use its tools for you.";

test("someone who leaves the organization during a turn: the agent hears why its call wasn't made, and the turn is finished", async () => {
  server.toolCall = () => {
    server.leftOrganization = LEFT;
    return { status: "pending", waitingFor: "approval" };
  };
  startRunner([EMAIL]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded", reply: LEFT });
  expect(server.toolCalls.get("t-1")).toHaveLength(1);
});

test("someone who had left before the tools were loaded: the turn says so, runs without them and is finished", async () => {
  server.leftOrganization = LEFT;
  startRunner([]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toBeTruthy();
  expect(server.events("t-1")).toContainEqual({ type: "status", text: LEFT });
});

test("a call the server can't be reached about is withdrawn, so its card closes", async () => {
  server.toolCall = () => ({ status: 503, detail: "Down." });
  startRunner([EMAIL]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ reply: expect.stringContaining("can't be reached") });
  expect(server.withdrawnCalls.get("t-1")).toEqual([server.toolCalls.get("t-1")![0].call.callId]);
});

test("a call to a turn the server gave up while this computer was away takes the turn up again", async () => {
  server.toolCall = (_call, times, turnId) => {
    if (times > 1) return { status: "done", text: "Sent.", isError: false };
    server.interrupted.add(turnId);
    return { status: "pending", waitingFor: "approval" };
  };
  startRunner([EMAIL]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded", reply: "Sent." });
  expect(server.interrupted.has("t-1")).toBe(false);
});

test("two turns at once have their own secrets, and each one's calls reach its own turn", async () => {
  // Neither is answered until both have called: they really run side by side.
  server.toolCall = (_call, _times, turnId) => (server.toolCalls.size === 2 ? { status: "done", text: `Sent for ${turnId}.`, isError: false } : { status: "pending", waitingFor: "approval" });
  startRunner([EMAIL]);
  for (const id of ["t-1", "t-2"]) server.addTurn(localTurn({ id }));
  await finished("t-1").toMatchObject({ reply: "Sent for t-1." });
  await finished("t-2").toMatchObject({ reply: "Sent for t-2." });
  const configs = record.lines().flatMap((line) => (line.mcpConfig ? [line.mcpConfig as { mcpServers: Record<string, { url: string }> }] : []));
  expect(configs).toHaveLength(2);
  const secrets = configs.flatMap(({ mcpServers }) => Object.values(mcpServers).map(({ url }) => url.split("/mcp/")[1]));
  expect(new Set(secrets).size).toBe(4); // a permission and a tools address for each turn
});

test("a lost connection asks again with the same call; a server that stays away is told to the agent", async () => {
  server.toolCall = (call, times) => {
    if (call.name === "calendar__list_events") return { status: 503, detail: "Busy" };
    return times === 1 ? { status: 503, detail: "Busy" } : { status: "done", text: "Sent.", isError: false };
  };
  startRunner([EMAIL, { name: "calendar__list_events" }]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded" });
  const answers = record.lines().filter((line) => line.toolCall);
  expect(answers).toEqual([
    { toolCall: "gmail__send_email", text: "Sent.", isError: false },
    { toolCall: "calendar__list_events", text: expect.stringContaining("It isn't known whether this was done."), isError: true },
  ]);
  const asked = server.toolCalls.get("t-1")!.map(({ call }) => `${call.name} ${call.callId}`);
  expect(asked).toHaveLength(5);
  expect(new Set(asked).size).toBe(2);
});

test("a call the server refuses is told to the agent in its words, once", async () => {
  server.toolCall = () => ({ status: 422, detail: "The arguments are too long." });
  startRunner([EMAIL]);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded", reply: "The arguments are too long." });
  expect(server.toolCalls.get("t-1")).toHaveLength(1);
});

test("a server from before the tools: the turn runs as it always did", async () => {
  server.tools = null;
  startRunner([], { FAKE_SCENARIO: "text" });
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded", reply: "Hello world" });
  expect(record.lines()[0]).toMatchObject({ system: "You fix bugs." });
  expect(server.events("t-1").some((event) => event.type === "status")).toBe(false);
});

test("tools that can't be loaded don't stop the turn, and the chat says so", async () => {
  const api = createDesktopApi({ link: { desktopId: "desk-1", token: TOKEN, apiOrigin: server.url }, fetch });
  expect((await api.listTools("t-0")).tools).toEqual([SEND_EMAIL, READ_CALENDAR]);
  server.tools = { tools: "broken" as never, instructions: "" };
  startRunner([], { FAKE_SCENARIO: "text" });
  server.addTurn(localTurn({ id: "t-1" }) as LocalTurn);
  await finished("t-1").toMatchObject({ status: "succeeded", reply: "Hello world" });
  expect(server.events("t-1")[0]).toEqual({ type: "status", text: "BotDesk's tools couldn't be loaded, so this turn runs without them." });
});

test("a server that refuses plans gets the step the plan is on, in every turn", async () => {
  server.unknownEvents.add("plan");
  const planning: AgentAdapter = {
    id: "claude-code",
    name: "Claude Code",
    detect: async () => AGENTS[0],
    runTurn: async (_input, io) => {
      io.emit({ type: "plan", steps: [{ text: "Fix the bug", status: "in_progress" }] });
      return { status: "succeeded", reply: "ok" };
    },
  };
  startRunner([], {}, new Map([["claude-code", planning]]));
  for (const id of ["t-1", "t-2"]) {
    server.addTurn(localTurn({ id }));
    await finished(id).toBeTruthy();
    expect(server.events(id)).toEqual([{ type: "status", text: "Fix the bug" }]);
  }
  expect(server.refusedBatches).toBe(2); // each turn finds out: the server may have been updated in between
});

/** A browser that asks to click "Add to cart", and does when that's allowed. */
const shop: Pick<Browsers, "available" | "call"> = {
  available: () => true,
  call: async (place, ask, name, args) => {
    expect([place, name, args]).toEqual([{ botId: expect.any(String), threadId: expect.any(String), folder: folder.dir, turnId: "t-1" }, "browser__click", { ref: 4, what: "Add to cart" }]);
    const { allowed, why } = await ask({ kind: "send", site: "shop.example.com", title: 'Click the "Add to cart" button', address: "https://shop.example.com/shoes" });
    return allowed ? { text: "In the cart", isError: false } : { text: why ?? "No", isError: true };
  },
};
const CLICK = { name: "browser__click", arguments: { ref: 4, what: "Add to cart" } };

test("a click in the bot's browser is asked about, waits for the person, and is a step of the turn", async () => {
  server.tools!.browserHolds = true;
  startRunner([CLICK], {}, undefined, shop);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded", reply: "In the cart" });

  const [{ ask }] = server.asks.get("t-1")!;
  expect(ask).toMatchObject({ tool: "browser", kind: "site-send", title: 'Click the "Add to cart" button', input: { site: "shop.example.com", address: "https://shop.example.com/shoes" } });
  const steps = server.events("t-1").filter((event) => event.type === "step");
  expect(steps).toEqual([
    { type: "step", id: expect.any(String), title: 'Click the "Add to cart" button', kind: "site-send", status: "running" },
    { type: "step", id: expect.any(String), title: 'Click the "Add to cart" button', kind: "site-send", status: "succeeded" },
  ]);
  expect(server.toolCalls.size).toBe(0);
});

test("a no reaches the agent in the person's words, and nothing is shown as done", async () => {
  server.tools!.browserHolds = true;
  server.permission = () => ({ decision: "deny", approvalId: null, message: "Denied by Ali." });
  startRunner([CLICK], {}, undefined, shop);
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ reply: expect.stringContaining("Denied by Ali.") });
  expect(server.events("t-1").filter((event) => event.type === "step")).toEqual([]);
});

test("the browser is offered only where the server knows it and the computer has one", async () => {
  server.tools!.browser = true; // what a server from before pages were held says
  startRunner([CLICK], {}, undefined, shop);
  server.addTurn(localTurn({ id: "older-server" }));
  await finished("older-server").toMatchObject({ status: "failed" }); // the agent has no such tool
  expect(server.asks.size).toBe(0);
});
