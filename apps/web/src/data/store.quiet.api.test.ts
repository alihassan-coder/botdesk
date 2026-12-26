import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import { QUIET_AFTER_MS, stir } from "@/lib/quiet";
import { apiMe, signInOnApi, withFakeApi } from "@/test/fake-api";
import { FakeEventSource } from "@/test/fake-event-source";

/* A page nobody uses lets a server sleep that does (ADR 0061), and misses nothing when somebody is back. */

const api = withFakeApi();
const RUNS = "GET /api/v1/orgs/o1/threads/t1/runs?active=true";
const PAGE = "GET /api/v1/orgs/o1/threads/t1/messages?limit=50";
const FOLLOW_UPS = "GET /api/v1/orgs/o1/follow-ups?threadId=t1";
const APPROVALS = "GET /api/v1/orgs/o1/approvals?status=all&threadId=t1";

const you = { type: "user", id: "u1" };
const scout = { type: "bot", id: "b1" };
const message = (id: string, text: string, author = scout, createdAt = "2026-11-12T09:00:00Z") => ({
  id, threadId: "t1", author, parts: [{ type: "text", text }], status: "complete", createdAt,
});
const run = (status: string, id = "r1") => ({
  id, botId: "b1", threadId: "t1", triggerMessageId: "m1", replyMessageId: null, status, stepsUsed: 1, maxSteps: 10, maxSeconds: 300,
  error: null, createdAt: "2026-11-12T09:00:00Z", startedAt: "2026-11-12T09:00:01Z", finishedAt: null,
});
const approval = (status: string) => ({
  id: "a1", runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: "x1", tool: "demo.send_email",
  title: "Send an email", summary: "Send an email to sara@acme.dev: Launch", riskClass: "external-send", reason: "", tainted: false,
  args: { to: "sara@acme.dev" }, finalArgs: null, argsSchema: null, preview: [{ label: "To", value: "sara@acme.dev" }],
  status, requestedAt: "2026-11-12T09:00:02Z", expiresAt: "2026-11-15T09:00:02Z", decidedAt: null, decidedBy: null,
});

const listed = (...runs: unknown[]) => (api.routes[RUNS] = { status: 200, body: { runs, lastEventId: 5000, replayFrom: 5000 } });
const page = (...messages: unknown[]) => (api.routes[PAGE] = { status: 200, body: messages });
const texts = () => state().messages.filter((m) => m.threadId === "t1").map((m) => (m.parts[0]?.type === "text" ? m.parts[0].text : m.parts[0]?.type));
const asked = (key: string) => api.sent.filter((r) => r.key === key).length;
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);
const move = () => window.dispatchEvent(new Event("pointermove"));
/** Longer than it may take to notice that it's quiet. */
const UNTIL_CLOSED = QUIET_AFTER_MS + 10_000;

let close = () => {};
const stream = () => FakeEventSource.last!;

beforeEach(async () => {
  vi.stubGlobal("EventSource", FakeEventSource);
  page(message("m1", "Hi Scout", you));
  api.routes[APPROVALS] = { status: 200, body: [] };
  listed();
  api.routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...apiMe, workerSleeps: true } };
  await signInOnApi();
  vi.useFakeTimers({ toFake: ["setTimeout", "setInterval", "clearTimeout", "clearInterval", "Date"] });
  stir();
  close = actions.openThread("t1");
  await pass(0);
  expect(state().threadLoads.t1?.status).toBe("ready");
});
afterEach(() => {
  close();
  vi.useRealTimers();
});

describe("a chat left open", () => {
  it("is let go two minutes after anybody or anything was last there, and asks nothing after that", async () => {
    const first = stream();
    await pass(QUIET_AFTER_MS - 20_000);
    expect(first.closed).toBe(false);
    first.emit("message_saved", { data: { message: message("m2", "Good morning!") } });
    await pass(QUIET_AFTER_MS - 20_000);
    expect(first.closed).toBe(false); // two minutes from its last word
    await pass(30_000);
    expect(first.closed).toBe(true);

    api.sent.length = 0;
    await pass(3 * 60 * 60_000);
    expect(api.sent).toEqual([]);
    expect(stream()).toBe(first);
  });

  it("is followed for as long as a bot works, however long nothing is heard of it", async () => {
    stream().emit("run_started", { runId: "r1", data: { botId: "b1" } });
    await pass(15 * 60_000);
    expect(stream().closed).toBe(false);
    stream().emit("message_saved", { runId: "r1", data: { message: message("m2", "Done.") } });
    stream().emit("run_finished", { runId: "r1", data: { status: "succeeded" } });
    await pass(UNTIL_CLOSED);
    expect(stream().closed).toBe(true);
  });

  it("is followed while your message waits its turn, so its answer shows", async () => {
    const sent = message("m5", "Anything new?", you, "2026-11-12T11:00:00Z");
    api.routes["POST /api/v1/orgs/o1/threads/t1/messages"] = { status: 201, body: { ...sent, runIds: ["r5"] } };
    actions.sendMessage("t1", "Anything new?");
    await pass(15 * 60_000);
    expect(stream().closed).toBe(false);
    stream().emit("message_saved", { runId: "r5", data: { message: message("m6", "Nothing.", scout, "2026-11-12T11:15:00Z") } });
    expect(texts()).toEqual(["Hi Scout", "Anything new?", "Nothing."]);
  });

  it("isn't followed for a bot that waits for a person", async () => {
    stream().emit("run_started", { runId: "r1", data: { botId: "b1" } });
    listed(run("waiting_approval"));
    api.routes[APPROVALS] = { status: 200, body: [approval("pending")] };
    stream().emit("approval_requested", { runId: "r1", data: { approval: approval("pending") } });
    await pass(UNTIL_CLOSED);
    expect(stream().closed).toBe(true);
  });
});

describe("coming back", () => {
  it.each([
    ["a move of the mouse", move],
    ["the window in front again", () => window.dispatchEvent(new Event("focus"))],
    ["a notification that arrived", stir],
  ])("with %s brings what was written meanwhile, and follows the chat again", async (_what, comeBack) => {
    await pass(UNTIL_CLOSED);
    const before = stream();
    page(message("m1", "Hi Scout", you), message("m2", "Your report is ready.", scout, "2026-11-12T11:00:00Z"));
    comeBack();
    await pass(0);
    expect(texts()).toEqual(["Hi Scout", "Your report is ready."]);
    expect(stream()).not.toBe(before);
    expect(stream().url).toContain("after=5000");

    stream().emit("message_saved", { data: { message: message("m3", "And the numbers.", scout, "2026-11-12T12:00:00Z") } });
    expect(texts()).toEqual(["Hi Scout", "Your report is ready.", "And the numbers."]);
  });

  it("asks once, however much the mouse moves", async () => {
    await pass(UNTIL_CLOSED);
    api.sent.length = 0;
    move();
    move();
    await pass(0);
    move();
    await pass(1_000);
    expect(asked(PAGE)).toBe(1);
  });

  it("never shows an approval as open that somebody decided meanwhile", async () => {
    stream().emit("run_started", { runId: "r1", data: { botId: "b1" } });
    stream().emit("approval_requested", { runId: "r1", data: { approval: approval("pending") } });
    expect(state().approvals.find((a) => a.id === "a1")?.status).toBe("pending");
    await pass(UNTIL_CLOSED);

    api.routes[APPROVALS] = { status: 200, body: [approval("approved")] };
    page(message("m1", "Hi Scout", you), message("m2", "Sent.", scout, "2026-11-12T11:00:00Z"));
    move();
    await pass(0);
    expect(state().approvals.find((a) => a.id === "a1")?.status).toBe("approved");
    expect(state().runs).toEqual([]);
    expect(state().bots[0].status).toBe("idle");
  });

  it("never shows a lesson as open that you answered somewhere else meanwhile", async () => {
    const LESSONS = "GET /api/v1/orgs/o1/lessons?threadId=t1";
    const lesson = (status: string) => ({
      id: "l1", botId: "b1", status, text: "Offer at most 10% off.", signal: "edited", about: "Send an email", forEveryone: false, taughtBy: "u1", threadId: "t1",
      createdAt: "2026-11-12T09:00:00Z", answeredAt: null, changedBy: null, changedAt: null, didntStick: false, replaces: { everyone: [], own: [] },
      canAnswer: true, canChange: true, canTeachEveryone: true,
    });
    api.routes[LESSONS] = { status: 200, body: [lesson("suggested")] };
    await actions.loadLessons("t1"); // its card is on screen
    await pass(UNTIL_CLOSED);

    api.routes[LESSONS] = { status: 200, body: [lesson("kept")] };
    move();
    await pass(0);
    expect(state().lessons.find((each) => each.id === "l1")?.status).toBe("kept");
  });

  it("knows that a bot which was at work has stopped to ask", async () => {
    stream().emit("run_started", { runId: "r1", data: { botId: "b1" } });
    await pass(30 * 60_000); // unheard for so long that nobody waits for it any more
    expect(stream().closed).toBe(true);
    listed(run("waiting_approval"));
    api.routes[APPROVALS] = { status: 200, body: [approval("pending")] };
    move();
    await pass(0);
    expect(state().runs).toMatchObject([{ id: "r1", status: "waiting_approval" }]);
    expect(state().approvals.find((a) => a.id === "a1")?.status).toBe("pending");
  });

  it("with a message keeps it, though the chat's list of replies was asked for before it", async () => {
    await pass(UNTIL_CLOSED);
    let answer = () => {};
    api.routes[RUNS] = { status: 200, body: { runs: [], lastEventId: 5000, replayFrom: 5000 }, wait: new Promise<void>((done) => (answer = done)) };
    const sent = message("m5", "Anything new?", you, "2026-11-12T11:00:00Z");
    api.routes["POST /api/v1/orgs/o1/threads/t1/messages"] = { status: 201, body: { ...sent, runIds: ["r5"] } };
    actions.sendMessage("t1", "Anything new?");
    await pass(0);
    expect(state().runs).toMatchObject([{ id: "r5", queued: true }]);

    page(message("m1", "Hi Scout", you), sent);
    listed(run("queued", "r5"));
    answer();
    await pass(0);
    expect(state().runs).toMatchObject([{ id: "r5", queued: true }]);
    expect(texts()).toEqual(["Hi Scout", "Anything new?"]);
    stream().emit("run_started", { runId: "r5", data: { botId: "b1" } });
    expect(state().runs).toMatchObject([{ id: "r5", botId: "b1" }]);
  });

  it("keeps the older messages you had scrolled up to", async () => {
    const newest = Array.from({ length: 50 }, (_, i) => message(`n${i}`, `New ${i}`, scout, new Date(Date.UTC(2026, 10, 12, 10, i)).toISOString()));
    page(...newest);
    close();
    close = actions.openThread("t1");
    await pass(0);
    const older = message("o1", "The first one", you, "2026-11-01T09:00:00Z");
    api.routes[`GET /api/v1/orgs/o1/threads/t1/messages?limit=50&before=${encodeURIComponent(newest[0].createdAt)}`] = { status: 200, body: [older] };
    await actions.loadOlderMessages("t1");
    expect(texts()[0]).toBe("The first one");
    expect(state().threadLoads.t1).toEqual({ status: "ready", hasOlder: false });

    await pass(UNTIL_CLOSED);
    move();
    await pass(0);
    expect(texts()).toHaveLength(51);
    expect(texts()[0]).toBe("The first one");
    expect(state().threadLoads.t1).toEqual({ status: "ready", hasOlder: false });
  });

  it("tries again by itself when it didn't work", async () => {
    await pass(UNTIL_CLOSED);
    api.routes[PAGE] = { status: 500, body: { detail: "Something broke." } };
    move();
    await pass(0);
    expect(texts()).toEqual(["Hi Scout"]);
    page(message("m1", "Hi Scout", you), message("m2", "Your report is ready.", scout, "2026-11-12T11:00:00Z"));
    await pass(10_000);
    expect(texts()).toEqual(["Hi Scout", "Your report is ready."]);
  });

  it("does nothing for a chat you closed", async () => {
    await pass(UNTIL_CLOSED);
    close();
    api.sent.length = 0;
    move();
    await pass(1_000);
    expect(asked(RUNS)).toBe(0);
  });
});

it("a chat that couldn't load because the database was away loads when it's back", async () => {
  close();
  const gone = { status: 503, body: { detail: "BotDesk can't reach its database.", code: "database_unavailable" } };
  for (const key of [RUNS, PAGE, APPROVALS, FOLLOW_UPS]) api.routes[key] = gone;
  close = actions.openThread("t1");
  await pass(0);
  expect(state().databaseAway).toBe(true);

  listed();
  page(message("m1", "Hi Scout", you), message("m2", "Your report is ready.", scout, "2026-11-12T11:00:00Z"));
  for (const key of [APPROVALS, FOLLOW_UPS]) api.routes[key] = { status: 200, body: [] };
  api.routes["GET /api/v1/auth/me"] = { status: 200, body: {} };
  await pass(15_000);
  expect(state().databaseAway).toBe(false);
  await pass(0);
  expect(texts()).toEqual(["Hi Scout", "Your report is ready."]);
});
