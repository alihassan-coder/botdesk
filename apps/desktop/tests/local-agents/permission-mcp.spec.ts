import { expect, test } from "@playwright/test";
import { startMcpServer } from "../../src/local-agents/mcp-server";
import { permissionEndpoint } from "../../src/local-agents/permission-mcp";

/** The turn's MCP server with only the permission tool, at `url`. */
async function startPermissionServer(decide: Parameters<typeof permissionEndpoint>[0], options?: Parameters<typeof startMcpServer>[1]) {
  const { urls, close } = await startMcpServer({ permission: permissionEndpoint(decide) }, options);
  return { url: urls.permission, close };
}

let server: Awaited<ReturnType<typeof startPermissionServer>> | null = null;
test.afterEach(async () => {
  await server?.close();
  server = null;
});

const call = (accept: string) => ({
  method: "POST",
  headers: { "content-type": "application/json", accept },
  body: JSON.stringify({ jsonrpc: "2.0", id: 9, method: "tools/call", params: { name: "permission", arguments: { tool_name: "Write", input: { file_path: "a.txt" } } } }),
});

test("only POST to the secret path, from no web page", async () => {
  server = await startPermissionServer(async () => ({ behavior: "deny", message: "no" }));
  const url = new URL(server.url);
  expect((await fetch(server.url)).status).toBe(405);
  expect((await fetch(server.url, { method: "DELETE" })).status).toBe(405);
  expect((await fetch(`${url.origin}/mcp/wrong`, { method: "POST", body: "{}" })).status).toBe(404);
  expect((await fetch(server.url, { method: "POST", headers: { origin: "https://evil.example.com" }, body: "{}" })).status).toBe(404);
  expect(url.hostname).toBe("127.0.0.1");
});

test("initialize, notifications and tools/list answer as JSON", async () => {
  server = await startPermissionServer(async () => ({ behavior: "deny", message: "no" }));
  const post = (body: unknown) => fetch(server!.url, { method: "POST", headers: { "content-type": "application/json", accept: "application/json, text/event-stream" }, body: JSON.stringify(body) });
  const init = await post({ jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {} } });
  expect(init.headers.get("content-type")).toContain("application/json");
  expect(await init.json()).toMatchObject({ id: 1, result: { protocolVersion: "2025-06-18", capabilities: { tools: {} } } });
  expect((await post({ jsonrpc: "2.0", method: "notifications/initialized" })).status).toBe(202);
  const list = (await (await post({ jsonrpc: "2.0", id: 2, method: "tools/list" })).json()) as { result: { tools: { name: string }[] } };
  expect(list.result.tools.map((t) => t.name)).toEqual(["permission"]);
  expect(await (await post({ jsonrpc: "2.0", id: 3, method: "resources/list" })).json()).toMatchObject({ error: { code: -32601 } });
});

test("a long wait keeps the connection alive, then answers as an event", async () => {
  let decide: (allow: boolean) => void = () => undefined;
  server = await startPermissionServer(
    (request) =>
      new Promise((resolve) => {
        decide = (allow) => resolve(allow ? { behavior: "allow", updatedInput: request.input } : { behavior: "deny", message: "no" });
      }),
    { keepAliveMs: 50 },
  );
  const response = await fetch(server.url, call("application/json, text/event-stream"));
  expect(response.headers.get("content-type")).toContain("text/event-stream");
  setTimeout(() => decide(true), 300);
  const text = await response.text();
  expect(text.match(/^: still waiting$/gm)?.length ?? 0).toBeGreaterThan(1);
  const data = JSON.parse(text.split("\n").find((line) => line.startsWith("data:"))!.slice(5));
  expect(JSON.parse(data.result.content[0].text)).toEqual({ behavior: "allow", updatedInput: { file_path: "a.txt" } });
});

test("a client that asked for progress hears it while it waits: Claude Code gives up on a call without any", async () => {
  server = await startPermissionServer(() => new Promise((resolve) => setTimeout(() => resolve({ behavior: "deny", message: "no" }), 300)), { keepAliveMs: 50 });
  const response = await fetch(server.url, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 9, method: "tools/call", params: { name: "permission", arguments: { tool_name: "Write", input: {} }, _meta: { progressToken: 42 } } }),
  });
  const messages = (await response.text()).split("\n").flatMap((line) => (line.startsWith("data:") ? [JSON.parse(line.slice(5))] : []));
  const progress = messages.filter((message) => message.method === "notifications/progress").map((message) => message.params);
  expect(progress.length).toBeGreaterThan(1);
  expect(progress.map((params) => params.progress)).toEqual(progress.map((_, index) => index + 1)); // it must always grow
  expect(progress.every((params) => params.progressToken === 42)).toBe(true);
  expect(messages.at(-1)).toMatchObject({ id: 9, result: { content: [{ type: "text" }] } });
});

test("a client that only takes JSON gets JSON; a stopped turn answers deny", async () => {
  server = await startPermissionServer(async () => {
    throw new Error("stopped");
  });
  const response = await fetch(server.url, call("application/json"));
  const body = (await response.json()) as { result: { content: { text: string }[] } };
  expect(JSON.parse(body.result.content[0].text)).toEqual({ behavior: "deny", message: "The turn was stopped." });
});

test("MCP's cancel notification withdraws the question it names, and only that one", async () => {
  const signals = new Map<string, AbortSignal>();
  const started = await startPermissionServer(
    (request, signal) =>
      new Promise((resolve) => {
        signals.set(String(request.input.file_path), signal);
        signal.addEventListener("abort", () => resolve({ behavior: "deny", message: "gone" }), { once: true });
      }),
  );
  server = started;
  const ask = (id: number, file: string) =>
    fetch(started.url, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
      body: JSON.stringify({ jsonrpc: "2.0", id, method: "tools/call", params: { name: "permission", arguments: { tool_name: "Write", input: { file_path: file } } } }),
    });
  const first = (await ask(7, "a.txt")).body!.getReader();
  const second = (await ask(8, "b.txt")).body!.getReader();
  await first.read();
  await second.read();
  await expect.poll(() => signals.size).toBe(2);

  const cancelled = await fetch(started.url, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", method: "notifications/cancelled", params: { requestId: 7, reason: "user moved on" } }),
  });

  expect(cancelled.status).toBe(202);
  await expect.poll(() => signals.get("a.txt")!.aborted, { timeout: 5_000 }).toBe(true);
  expect(signals.get("b.txt")!.aborted).toBe(false);
  // Done with both streams: nothing is left open for the test process to wait on.
  await Promise.all([first.cancel(), second.cancel()]);
});

test("a question whose caller hangs up is withdrawn", async () => {
  let withdrawn: AbortSignal | null = null;
  server = await startPermissionServer(
    (_request, signal) =>
      new Promise((resolve) => {
        withdrawn = signal;
        signal.addEventListener("abort", () => resolve({ behavior: "deny", message: "gone" }), { once: true });
      }),
  );
  const controller = new AbortController();
  const response = await fetch(server.url, { ...call("application/json, text/event-stream"), signal: controller.signal });
  const reader = response.body!.getReader();
  await reader.read(); // the first keep-alive: the question is waiting
  expect(withdrawn!.aborted).toBe(false);
  controller.abort();
  await expect.poll(() => withdrawn!.aborted, { timeout: 5_000 }).toBe(true);
});
