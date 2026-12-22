import { expect, test } from "@playwright/test";
import { connect as connectSocket } from "node:net";
import { isBotToolName, toolsEndpoint, type TurnTools } from "../../src/local-agents/bot-tools";
import { startMcpServer, type McpServer } from "../../src/local-agents/mcp-server";
import type { BotToolResult, WaitingFor } from "../../src/local-agents/types";
import { botTools, READ_CALENDAR, SEND_EMAIL } from "./helpers";

let server: McpServer<"tools"> | null = null;
test.afterEach(async () => {
  await server?.close();
  server = null;
});

/** A connection of an agent to the turn's tools; `session` is what it was given at the start. */
async function connect(url: string) {
  const post = (body: unknown, session?: string, signal?: AbortSignal) =>
    fetch(url, {
      method: "POST",
      signal,
      headers: { "content-type": "application/json", accept: "application/json, text/event-stream", ...(session ? { "mcp-session-id": session } : {}) },
      body: JSON.stringify({ jsonrpc: "2.0", ...(body as object) }),
    });
  const session = (await post({ id: 0, method: "initialize", params: { protocolVersion: "2025-06-18" } })).headers.get("mcp-session-id")!;
  return {
    session,
    start: (id: number, name: string, args: unknown = {}, signal?: AbortSignal) => post({ id, method: "tools/call", params: { name, arguments: args } }, session, signal),
    async call(id: number, name: string, args: unknown = {}): Promise<{ text: string; isError: boolean }> {
      const text = await (await this.start(id, name, args)).text();
      const { result } = JSON.parse(text.split("\n").filter((line) => line.startsWith("data:")).at(-1)!.slice(5));
      return { text: result.content[0].text, isError: result.isError === true };
    },
    cancel: (id: number) => post({ method: "notifications/cancelled", params: { requestId: id } }, session),
    list: async () => (await (await post({ id: 99, method: "tools/list" }, session)).json()).result.tools,
  };
}

async function serve(tools: TurnTools, holdMs?: number, droppedMs?: number) {
  server = await startMcpServer({ tools: toolsEndpoint(tools, { holdMs, droppedMs }) }, { keepAliveMs: 50 });
  return server.urls.tools;
}

/** The bot's tools, whose calls wait until the test decides them. */
function pendingTools(waitingFor: WaitingFor = "approval") {
  const open = new Map<string, { finish(result: BotToolResult): void; withdrawn: AbortSignal }>();
  const { tools, calls } = botTools(
    (call, watch) =>
      new Promise((resolve) => {
        watch.waiting(waitingFor);
        open.set(call.callId, { finish: resolve, withdrawn: watch.withdrawn });
      }),
  );
  return { tools, calls, open: (index: number) => open.get(calls[index].callId)! };
}

test("the agent sees the bot's tools as the server gave them, and one to wait with", async () => {
  const agent = await connect(await serve(botTools().tools));
  expect(await agent.list()).toEqual([
    { name: "gmail__send_email", title: "Send an email", description: SEND_EMAIL.description, inputSchema: SEND_EMAIL.inputSchema, annotations: { title: "Send an email", readOnlyHint: false } },
    { name: "calendar__list_events", title: "List events", description: READ_CALENDAR.description, inputSchema: { type: "object" }, annotations: { title: "List events", readOnlyHint: true } },
    expect.objectContaining({ name: "botdesk_wait", annotations: { readOnlyHint: true } }),
  ]);
});

test("a call answers with the tool's words, and says when it failed", async () => {
  const { tools, calls } = botTools((call) => (call.name === "gmail__send_email" ? { text: "Denied by Ali.", isError: true } : { text: "Standup at 10.", isError: false }));
  const agent = await connect(await serve(tools));
  expect(await agent.call(1, "calendar__list_events", { day: "today" })).toEqual({ text: "Standup at 10.", isError: false });
  expect(await agent.call(2, "gmail__send_email", { to: "sara@example.com" })).toEqual({ text: "Denied by Ali.", isError: true });
  expect(calls.map(({ name, arguments: args }) => [name, args])).toEqual([["calendar__list_events", { day: "today" }], ["gmail__send_email", { to: "sara@example.com" }]]);
  expect(new Set(calls.map((call) => call.callId)).size).toBe(2);
});

test("a call that waits longer than the agent allows says so, and botdesk_wait gets its result; nothing is withdrawn", async () => {
  const { tools, calls, open } = pendingTools();
  const agent = await connect(await serve(tools, 150));

  const early = await agent.call(1, "gmail__send_email", { to: "sara@example.com" });
  expect(early.isError).toBe(false);
  expect(early.text).toMatch(/^Not done yet: gmail__send_email is waiting for a person to approve it in BotDesk\./);
  const { callId } = calls[0];
  expect(early.text).toContain(`callId "${callId}"`);

  expect((await agent.call(2, "botdesk_wait", { callId })).text).toMatch(/^Not done yet/);
  expect(open(0).withdrawn.aborted).toBe(false);

  const waiting = agent.call(3, "botdesk_wait", { callId });
  open(0).finish({ text: "Sent.", isError: false });
  expect(await waiting).toEqual({ text: "Sent.", isError: false });
  expect(await agent.call(4, "botdesk_wait", { callId })).toEqual({ text: "Sent.", isError: false }); // asking again is fine
  expect(calls).toHaveLength(1);
});

test("what it waits for is in the words", async () => {
  const teammate = pendingTools("teammate");
  const agent = await connect(await serve(teammate.tools, 50));
  expect((await agent.call(1, "gmail__send_email")).text).toContain("waiting for a teammate");
  expect(await agent.call(2, "botdesk_wait", { callId: "call_made_up" })).toEqual({ text: expect.stringContaining('no call "call_made_up"'), isError: true });
});

test("cancelling a call withdraws it, but cancelling a wait doesn't", async () => {
  const { tools, calls, open } = pendingTools();
  const agent = await connect(await serve(tools, 300));
  const first = (await agent.start(1, "gmail__send_email")).body!.getReader();
  await first.read();
  await agent.cancel(1);
  await expect.poll(() => open(0).withdrawn.aborted).toBe(true);

  await agent.call(2, "gmail__send_email"); // answered early
  const wait = (await agent.start(3, "botdesk_wait", { callId: calls[1].callId })).body!.getReader();
  await wait.read();
  await agent.cancel(3);
  await wait.cancel();
  await new Promise((resolve) => setTimeout(resolve, 200));
  expect(open(1).withdrawn.aborted).toBe(false);
  await first.cancel();
});

const TO_SARA = { to: "sara@example.com", body: { text: "Hi", cc: ["ali@example.com"] } };

/** Makes a call and loses the connection while it waits. */
async function dropped(agent: Awaited<ReturnType<typeof connect>>, args: unknown = TO_SARA) {
  const connection = new AbortController();
  const response = await agent.start(1, "gmail__send_email", args, connection.signal);
  await response.body!.getReader().read();
  connection.abort();
}

test("a call made again on a new connection keeps its id, so the server does it once", async () => {
  const { tools, calls, open } = pendingTools();
  const url = await serve(tools);
  await dropped(await connect(url));
  const again = (await connect(url)).call(7, "gmail__send_email", { body: TO_SARA.body, to: TO_SARA.to });
  await new Promise((resolve) => setTimeout(resolve, 100));
  open(0).finish({ text: "Sent.", isError: false });
  expect(await again).toEqual({ text: "Sent.", isError: false });
  expect(calls).toHaveLength(1);
  expect(open(0).withdrawn.aborted).toBe(false);
});

test("a lost connection withdraws the call when the agent doesn't come back; made again later, it still keeps its id", async () => {
  const { tools, calls, open } = pendingTools();
  const url = await serve(tools, undefined, 100);
  const agent = await connect(url);
  await dropped(agent);
  const first = open(0).withdrawn;
  await expect.poll(() => first.aborted).toBe(true);

  const again = agent.call(2, "gmail__send_email", TO_SARA);
  await expect.poll(() => calls.length).toBe(2); // the server is asked again, about the same call
  expect(calls[1]).toEqual(calls[0]);
  open(1).finish({ text: "Sent before you left.", isError: false });
  expect(await again).toEqual({ text: "Sent before you left.", isError: false });
});

test("the model making the same call again instead of waiting gets the call that waits", async () => {
  const { tools, calls, open } = pendingTools();
  const agent = await connect(await serve(tools, 100));
  expect((await agent.call(1, "gmail__send_email", TO_SARA)).text).toMatch(/^Not done yet/);
  expect((await agent.call(2, "gmail__send_email", TO_SARA)).text).toMatch(/^Not done yet/);
  open(0).finish({ text: "Sent.", isError: false });
  expect((await agent.call(3, "gmail__send_email", TO_SARA)).text).toBe("Sent.");
  expect(calls).toHaveLength(1);
});

test("once the agent has the answer, or with other arguments, or side by side, a call is a new one", async () => {
  const { tools, calls } = botTools(async () => {
    await new Promise((resolve) => setTimeout(resolve, 100));
    return { text: "Sent.", isError: false };
  });
  const agent = await connect(await serve(tools));
  await agent.call(1, "gmail__send_email", TO_SARA);
  await agent.call(2, "gmail__send_email", TO_SARA);
  await Promise.all([agent.call(3, "gmail__send_email", { to: "ali@example.com" }), agent.call(4, "gmail__send_email", { to: "ali@example.com" })]);
  expect(new Set(calls.map((call) => call.callId)).size).toBe(4);
  // The very same request sent again is not: its answer was lost on the way.
  await agent.call(4, "gmail__send_email", { to: "ali@example.com" });
  expect(calls).toHaveLength(4);
});

test("the turn knows when the agent stands still for a call", async () => {
  const { tools, calls } = pendingTools();
  const holds: string[] = [];
  const agent = await connect(await serve({ ...tools, hold: (callId, on) => holds.push(`${on ? "stands still" : "goes on"} ${callId}`) }, 100));
  await agent.call(1, "gmail__send_email");
  const { callId } = calls[0];
  expect(holds).toEqual([`stands still ${callId}`, `goes on ${callId}`]);
  await agent.call(2, "botdesk_wait", { callId });
  expect(holds).toHaveLength(4);
});

test("two connections of one agent use the same request ids: a cancel only reaches its own", async () => {
  const { tools, open, calls } = pendingTools();
  const url = await serve(tools);
  const main = await connect(url);
  const subagent = await connect(`${url}?codemode=false`); // OpenCode adds a query of its own
  const readers = [];
  for (const agent of [main, subagent]) {
    const reader = (await agent.start(1, "gmail__send_email")).body!.getReader();
    await reader.read();
    readers.push(reader);
  }
  await expect.poll(() => calls.length).toBe(2);
  await subagent.cancel(1);
  await expect.poll(() => open(1).withdrawn.aborted).toBe(true);
  expect(open(0).withdrawn.aborted).toBe(false);
  await Promise.all(readers.map((reader) => reader.cancel()));
});

test("a connection stays open while the model thinks, so the next call isn't lost on one that's closing", async () => {
  const url = new URL(await serve(botTools().tools));
  const socket = connectSocket(Number(url.port), "127.0.0.1");
  let answers = "";
  let ended = false;
  socket.on("data", (chunk) => (answers += String(chunk)));
  socket.on("end", () => (ended = true));
  const body = JSON.stringify({ jsonrpc: "2.0", id: 1, method: "ping" });
  const ask = () => socket.write(`POST ${url.pathname} HTTP/1.1\r\nHost: ${url.host}\r\nContent-Type: application/json\r\nContent-Length: ${body.length}\r\n\r\n${body}`);
  ask();
  await new Promise((resolve) => setTimeout(resolve, 7_000)); // Node's own limit is 5 s, and one more to be polite
  expect(ended).toBe(false);
  ask();
  await expect.poll(() => answers.split("HTTP/1.1 200").length - 1).toBe(2);
  socket.destroy();
});

test("only an agent's own way of naming one of these tools counts as one", () => {
  const list = [SEND_EMAIL];
  for (const name of ["botdesk_tools_gmail__send_email", "mcp__botdesk_tools__gmail__send_email", "botdesk_tools-gmail__send_email", "botdesk_tools/gmail__send_email", "botdesk_tools_botdesk_wait"]) {
    expect(isBotToolName(name, list), name).toBe(true);
  }
  for (const name of ["gmail__send_email", "botdesk_tools_delete_everything", "Run botdesk_tools_gmail__send_email", "botdesk_tools_gmail__send_email; rm -rf .", "botdesk_tools"]) {
    expect(isBotToolName(name, list), name).toBe(false);
  }
});
