import { expect, test } from "@playwright/test";
import { EventBatch } from "../../src/local-agents/event-batch";
import type { TurnEvent } from "../../src/local-agents/types";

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

test("closing leaves no timer behind", async () => {
  const timers = () => process.getActiveResourcesInfo().filter((kind) => kind === "Timeout").length;
  const before = timers();
  const batch = new EventBatch(async () => ({ stop: false }), { batchMs: 5, heartbeatMs: 60_000 }, callbacks);
  batch.push({ type: "text", text: "x" });
  await batch.close();
  expect(timers()).toBe(before);
});
