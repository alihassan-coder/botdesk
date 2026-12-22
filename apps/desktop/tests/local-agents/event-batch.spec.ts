import { expect, test } from "@playwright/test";
import { EventBatch } from "../../src/local-agents/event-batch";
import { DesktopApiError } from "../../src/local-agents/server-api";
import type { PlanStep, TurnEvent } from "../../src/local-agents/types";

/** A server whose answers wait until the test lets them go. */
function slowServer() {
  const batches: TurnEvent[][] = [];
  const waiting: (() => void)[] = [];
  return {
    batches,
    send: (events: TurnEvent[]) => {
      batches.push(structuredClone(events)); // what went over the wire, as it was then
      return new Promise<{ stop: boolean }>((resolve) => waiting.push(() => resolve({ stop: false })));
    },
    answerAll: () => waiting.splice(0).forEach((answer) => answer()),
    pending: () => waiting.length,
    text: () => batches.flat().flatMap((event) => (event.type === "text" ? [event.text] : [])).join(""),
  };
}

const callbacks = { onStop: () => undefined, onGone: () => undefined, onUnauthorized: () => undefined };

test("text that arrives while a batch is on its way reaches the server exactly once", async () => {
  const server = slowServer();
  const batch = new EventBatch(server.send, { batchMs: 5, heartbeatMs: 60_000 }, callbacks);
  batch.push({ type: "text", text: "Hel" });
  await expect.poll(() => server.pending()).toBe(1); // "Hel" is on its way
  batch.push({ type: "text", text: "lo, " });
  batch.push({ type: "text", text: "world" });
  const flushed = batch.flush(); // as a permission question does
  server.answerAll();
  await expect.poll(() => server.pending()).toBe(1);
  server.answerAll();
  await flushed;
  const closed = batch.close();
  server.answerAll();
  await closed;
  expect(server.text()).toBe("Hello, world");
  expect(server.batches).toEqual([[{ type: "text", text: "Hel" }], [{ type: "text", text: "lo, world" }]]);
});

test("events dropped to save room are never ones already on their way", async () => {
  const server = slowServer();
  const batch = new EventBatch(server.send, { batchMs: 5, heartbeatMs: 60_000 }, callbacks);
  batch.push({ type: "status", text: "Thinking" });
  await expect.poll(() => server.pending()).toBe(1);
  for (let i = 0; i < 2_100; i++) batch.push({ type: "step", id: `s${i}`, title: "Read", kind: "read", status: "running" });
  server.answerAll();
  await expect.poll(() => server.pending()).toBe(1);
  expect(server.batches[0]).toEqual([{ type: "status", text: "Thinking" }]);
  expect(server.batches[1][0]).toMatchObject({ type: "step" });
  const closing = batch.close();
  for (let i = 0; i < 20 && server.pending() > 0; i++) {
    server.answerAll();
    await new Promise((resolve) => setTimeout(resolve, 5));
  }
  await closing;
  expect(server.batches.slice(1).flat()).toHaveLength(2_000);
});

test("events that couldn't be sent are tried again, in order, without losing new text", async () => {
  let fail = true;
  const sent: TurnEvent[][] = [];
  const batch = new EventBatch(
    async (events) => {
      if (fail) {
        fail = false;
        throw new Error("offline");
      }
      sent.push(structuredClone(events));
      return { stop: false };
    },
    { batchMs: 5, heartbeatMs: 60_000 },
    callbacks,
  );
  batch.push({ type: "text", text: "one " });
  await batch.flush(); // fails: kept
  batch.push({ type: "text", text: "two" });
  await batch.close();
  expect(sent.flat().map((event) => (event.type === "text" ? event.text : "")).join("")).toBe("one two");
});

const step = (text: string, status: PlanStep["status"]): PlanStep => ({ text, status });

test("only the newest plan goes out, cut to what the API takes", async () => {
  const sent: TurnEvent[] = [];
  const batch = new EventBatch(async (events) => (sent.push(...events), { stop: false }), { batchMs: 60_000, heartbeatMs: 60_000 }, callbacks);
  batch.push({ type: "plan", steps: [step("Old", "pending")] });
  batch.push({ type: "text", text: "Hi" });
  batch.push({ type: "plan", steps: [step("x".repeat(300), "in_progress"), step("  ", "pending"), ...Array.from({ length: 40 }, (_, i) => step(`Step ${i}`, "pending"))] });
  await batch.close();
  expect(sent.map((event) => event.type)).toEqual(["text", "plan"]);
  const plan = sent[1] as Extract<TurnEvent, { type: "plan" }>;
  expect(plan.steps).toHaveLength(30);
  expect(plan.steps[0].text.length).toBeLessThanOrEqual(200);
  expect(plan.steps[1].text).toBe("Step 0");
});

test("a server from before sessions and plans gets the other events again, and the current step as a status line from then on", async () => {
  const accepted: TurnEvent[][] = [];
  let calls = 0;
  const batch = new EventBatch(
    async (events) => {
      calls++;
      if (events.some((event) => event.type === "plan" || event.type === "session")) throw new DesktopApiError(422, "Unknown event type");
      accepted.push(structuredClone(events));
      return { stop: false };
    },
    { batchMs: 60_000, heartbeatMs: 60_000 },
    callbacks,
  );
  batch.push({ type: "session", id: "sess-1" });
  batch.push({ type: "text", text: "Looking." });
  batch.push({ type: "plan", steps: [step("Read the test", "in_progress"), step("Fix the bug", "pending")] });
  await batch.flush();
  batch.push({ type: "session", id: "sess-2" });
  batch.push({ type: "plan", steps: [step("Read the test", "completed"), step("Fix the bug", "in_progress")] });
  await batch.close();
  expect(accepted).toEqual([[{ type: "text", text: "Looking." }, { type: "status", text: "Read the test" }], [{ type: "status", text: "Fix the bug" }]]);
  expect(calls).toBe(4); // without the session, then without the plan, and never tried again
});

test("a server that takes plans but no sessions keeps its plans", async () => {
  const accepted: TurnEvent[] = [];
  const batch = new EventBatch(
    async (events) => {
      if (events.some((event) => event.type === "session")) throw new DesktopApiError(422, "Unknown event type");
      accepted.push(...events);
      return { stop: false };
    },
    { batchMs: 60_000, heartbeatMs: 60_000 },
    callbacks,
  );
  batch.push({ type: "session", id: "sess-1" });
  batch.push({ type: "plan", steps: [step("Read the test", "in_progress")] });
  await batch.close();
  expect(accepted).toEqual([{ type: "plan", steps: [{ text: "Read the test", status: "in_progress" }] }]);
});

test("flush says whether the server has everything", async () => {
  let up = false;
  const batch = new EventBatch(
    async () => {
      if (!up) throw new Error("offline");
      return { stop: false };
    },
    { batchMs: 60_000, heartbeatMs: 60_000 },
    callbacks,
  );
  expect(await batch.flush()).toBe(true); // nothing to send
  batch.push({ type: "text", text: "Looking." });
  expect(await batch.flush()).toBe(false);
  up = true;
  expect(await batch.flush()).toBe(true);
  await batch.close();
});

test("however many steps pile up while the server is away, it still hears that files were read", async () => {
  const accepted: TurnEvent[] = [];
  let up = false;
  const batch = new EventBatch(
    async (events) => {
      if (!up) throw new Error("offline");
      accepted.push(...events);
      return { stop: false };
    },
    { batchMs: 60_000, heartbeatMs: 60_000 },
    callbacks,
  );
  batch.push({ type: "step", id: "read-1", title: "Read .env", kind: "read", status: "succeeded" });
  for (let i = 0; i < 2_100; i++) batch.push({ type: "step", id: `edit-${i}`, title: "Edit a.ts", kind: "edit", status: "succeeded" });
  up = true;
  await batch.close();
  expect(accepted).toHaveLength(2_000);
  expect(accepted[0]).toMatchObject({ id: "read-1", kind: "read" });
});

test("closing leaves no timer behind", async () => {
  const timers = () => process.getActiveResourcesInfo().filter((kind) => kind === "Timeout").length;
  const before = timers();
  const batch = new EventBatch(async () => ({ stop: false }), { batchMs: 5, heartbeatMs: 60_000 }, callbacks);
  batch.push({ type: "text", text: "x" });
  await batch.close();
  expect(timers()).toBe(before);
});
