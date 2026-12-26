import { expect, test } from "@playwright/test";
import { join } from "node:path";
import type { AgentAdapter, TurnIO, TurnResult } from "../../src/local-agents/agents/adapter";
import { Browsers } from "../../src/local-agents/browser/browsers";
import type { BrowseAnswer, BrowseAsk } from "../../src/local-agents/browser/tools";
import { Runner } from "../../src/local-agents/runner";
import { createDesktopApi } from "../../src/local-agents/server-api";
import type { AgentId, DetectedAgent } from "../../src/local-agents/types";
import { FakeDesktopServer, TOKEN } from "./fake-server";
import { fakeEnv, localTurn, tempFolder } from "./helpers";

/* The bots' browser as part of a turn (ADR 0058, 0064): what the server is asked, and what a wait does to the calls after it. */

const ready: DetectedAgent = { id: "claude-code", name: "Claude Code", version: "2.1.347", status: "ready", detail: null, signInCommand: "claude", usesApiKey: false, models: [{ id: "default", name: "Default" }] };
const SITE = "https://shop.example.com/";

let server: FakeDesktopServer;
let folder: ReturnType<typeof tempFolder>;
let runner: Runner | null = null;

test.beforeEach(async () => {
  server = await new FakeDesktopServer().start();
  server.tools = { tools: [], instructions: "", browserHolds: true };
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

/** A browser that does what it's told, and notes it. */
function pretend(does: (ask: Parameters<Browsers["call"]>[1], args: Record<string, unknown>) => Promise<{ text: string; isError: boolean }>) {
  const did: string[] = [];
  const browsers: Pick<Browsers, "available" | "call"> = {
    available: () => true,
    call: async (_place, ask, name, args) => (did.push(name), does(ask, args)),
  };
  return { browsers, did };
}
const SENDS = [{ method: "POST", address: `${SITE}order`, fields: [{ label: "note", value: "Ring twice" }], unread: "", through: null }];
const CLICK: BrowseAsk = { kind: "send", site: "shop.example.com", title: 'Click the "Place order" button', address: SITE, sends: SENDS };

test("a call that's sent again is done once: the second one gets the first one's answer, also after it ended", async () => {
  server.permission = () => ({ decision: "allow", approvalId: "appr-1", message: null });
  let agreed = false;
  const { browsers, did } = pretend(async (ask) => {
    const { allowed } = await ask(CLICK);
    agreed = true;
    await new Promise((resolve) => setTimeout(resolve, 200));
    return { text: allowed ? "Ordered" : "Not ordered", isError: false };
  });
  startRunner(browsers, async (io) => {
    const dropped = new AbortController();
    const call = { callId: "call-1", name: "browser__click", arguments: { ref: 1 } };
    const watch = { withdrawn: dropped.signal, waiting: () => undefined };
    const first = io.tools!.call(call, watch);
    await expect.poll(() => agreed).toBe(true);
    dropped.abort(); // the connection broke, while it was being done
    const again = [io.tools!.call(call, { ...watch, withdrawn: new AbortController().signal }), first];
    const answers = (await Promise.all(again)).map(({ text }) => text);
    answers.push((await io.tools!.call(call, { ...watch, withdrawn: new AbortController().signal })).text);
    return answers.join(", ");
  });
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded", reply: "Ordered, Ordered, Ordered" });
  expect(did).toEqual(["browser__click"]);
  expect(server.asks.get("t-1")).toHaveLength(1);
});

test("the person did something in the window: the question ends on the server before anything is asked anew, also when the turn waits without its agent", async () => {
  let isParked = false;
  server.permission = ({ requestId }) => (requestId === "browser:call-2" ? { decision: "allow", approvalId: "appr-2", message: null } : { decision: "pending", approvalId: "appr-1", message: null, park: isParked });
  let dropped = new AbortController();
  const answers: BrowseAnswer[] = [];
  const known: number[] = [];
  const { browsers } = pretend(async (ask) => {
    answers.push(await ask(CLICK, dropped.signal));
    known.push(server.withdrawn.get("t-1")?.length ?? 0);
    return { text: "Done", isError: false };
  });
  const r = startRunner(browsers, async (io, turnId) => {
    if (turnId === "parked") return makes(io, "call-3", "click");
    server.failWithdraws = 2;
    const first = makes(io, "call-1", "click");
    await expect.poll(() => server.asks.get("t-1")?.length ?? 0).toBeGreaterThan(0);
    dropped.abort();
    dropped = new AbortController();
    return `${await first}, ${await makes(io, "call-2", "click")}`;
  });
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded" });
  expect(answers.map(({ allowed }) => allowed)).toEqual([false, true]);
  expect(server.withdrawn.get("t-1")).toEqual(["browser:call-1 (person-acted)"]);
  expect(known).toEqual([expect.any(Number), 1]);
  isParked = true;
  server.addTurn(localTurn({ id: "parked" }));
  await expect.poll(() => answers.at(-1)).toMatchObject({ allowed: false, later: true });
  await expect.poll(() => r.activeTurns()).toEqual([]);
  dropped.abort();
  await expect.poll(() => server.withdrawn.get("parked")).toEqual(["browser:call-3 (person-acted)"]);
});

test("when the person is needed in the browser, the chat says on which site, in BotDesk's words", async () => {
  const { browsers } = pretend(async (ask, args) => {
    await ask({ kind: "person", site: "evil.example.net", title: String(args.why), address: "https://evil.example.net/" });
    return { text: "Shown", isError: false };
  });
  startRunner(browsers, (io) => makes(io, "call-1", "ask_person", { why: "Sign in to your Google account" }));
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded" });
  expect(server.events("t-1")).toContainEqual({ type: "status", text: "Needs you on evil.example.net, in its browser: Sign in to your Google account" });
  expect(server.asks.has("t-1")).toBe(false); // it shows a window, nothing else
});

test("the server hears what a yes is for: the kind of step, the page it's on, where a link was and all that would be sent", async () => {
  server.permission = () => ({ decision: "allow", approvalId: null, message: null, mayLeaveSite: true });
  const answers: BrowseAnswer[] = [];
  const { browsers } = pretend(async (ask) => {
    answers.push(await ask({ ...CLICK, picture: Buffer.from("a picture") }));
    answers.push(await ask({ kind: "read", site: "other.example.org", title: "Follow", address: "https://other.example.org/", link: "results" }));
    answers.push(await ask({ kind: "type", site: "shop.example.com", title: "Type", address: SITE, text: "é".repeat(12_000) }));
    return { text: "Done", isError: false };
  });
  startRunner(browsers, (io) => makes(io, "call-1", "click"));
  server.addTurn(localTurn({ id: "t-1" }));
  await finished("t-1").toMatchObject({ status: "succeeded" });
  expect(server.asks.get("t-1")!.map(({ ask }) => ask.input)).toEqual([
    { site: "shop.example.com", action: CLICK.title, address: SITE, sends: SENDS },
    { site: "other.example.org", action: "Follow", address: "https://other.example.org/", link: "results" },
  ]);
  expect(server.asks.get("t-1")!.map(({ ask }) => ask.kind)).toEqual(["site-send", "site-read"]);
  expect(server.asks.get("t-1")!.map(({ ask }) => ask.picture)).toEqual([Buffer.from("a picture").toString("base64"), undefined]); // beside what the yes is for
  expect(new Set(server.asks.get("t-1")!.map(({ ask }) => ask.requestId)).size).toBe(2); // each is a question of its own
  expect(answers[0]).toEqual({ allowed: true, elsewhere: true });
  expect(answers[2]).toMatchObject({ allowed: false, why: expect.stringContaining("too long") }); // never cut: a person would approve what they can't see
});
