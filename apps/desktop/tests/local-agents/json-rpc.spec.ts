import { expect, test } from "@playwright/test";
import { PassThrough } from "node:stream";
import { JsonRpcPeer, RpcError } from "../../src/local-agents/process/json-rpc";

/** The other side of the pipe: what the peer wrote, and a way to answer as the program. */
function wire(options: { jsonrpcField: boolean; onRequest?: (method: string, params: unknown) => Promise<unknown> }) {
  const toProgram = new PassThrough();
  const fromProgram = new PassThrough();
  const written: Record<string, unknown>[] = [];
  let buffer = "";
  toProgram.setEncoding("utf8").on("data", (chunk: string) => {
    buffer += chunk;
    let index: number;
    while ((index = buffer.indexOf("\n")) >= 0) {
      written.push(JSON.parse(buffer.slice(0, index)));
      buffer = buffer.slice(index + 1);
    }
  });
  const notifications: { method: string; params: unknown }[] = [];
  const peer = new JsonRpcPeer({
    input: fromProgram,
    output: toProgram,
    jsonrpcField: options.jsonrpcField,
    onNotification: (method, params) => notifications.push({ method, params }),
    onRequest: options.onRequest,
  });
  const send = (message: unknown) => fromProgram.write(`${JSON.stringify(message)}\n`);
  return { peer, written, notifications, send, fromProgram };
}

test("requests get their answers, matched by id, with the jsonrpc field when the protocol has it", async () => {
  const { peer, written, send } = wire({ jsonrpcField: true });
  const first = peer.request("initialize", { protocolVersion: 1 });
  const second = peer.request("session/new", { cwd: "/x" });
  await expect.poll(() => written.length).toBe(2);
  expect(written[0]).toEqual({ jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: 1 } });
  send({ jsonrpc: "2.0", id: written[1].id, result: { sessionId: "ses_1" } });
  send({ jsonrpc: "2.0", id: written[0].id, result: { protocolVersion: 1 } });
  expect(await first).toEqual({ protocolVersion: 1 });
  expect(await second).toEqual({ sessionId: "ses_1" });
});

test("codex leaves the jsonrpc field out, both ways", async () => {
  const { peer, written, send, notifications } = wire({ jsonrpcField: false });
  const answer = peer.request("account/read", {});
  peer.notify("initialized", undefined);
  await expect.poll(() => written.length).toBe(2);
  expect(written[0]).toEqual({ id: 1, method: "account/read", params: {} });
  expect(written[1]).toEqual({ method: "initialized" });
  send({ method: "account/updated", params: { authMode: "chatgpt" } });
  send({ id: 1, result: { account: null } });
  expect(await answer).toEqual({ account: null });
  expect(notifications).toEqual([{ method: "account/updated", params: { authMode: "chatgpt" } }]);
});

test("errors come back as RpcError with the program's code", async () => {
  const { peer, written, send } = wire({ jsonrpcField: true });
  const answer = peer.request("session/new", {});
  await expect.poll(() => written.length).toBe(1);
  send({ jsonrpc: "2.0", id: 1, error: { code: -32000, message: "Authentication required" } });
  const error = await answer.catch((e: unknown) => e);
  expect(error).toBeInstanceOf(RpcError);
  expect(error).toMatchObject({ code: -32000, message: "Authentication required" });
});

test("the program's own requests are answered by the handler, and unknown methods get -32601", async () => {
  const { written, send } = wire({
    jsonrpcField: true,
    onRequest: async (method, params) => {
      if (method === "session/request_permission") return { outcome: { outcome: "selected", optionId: (params as { pick: string }).pick } };
      throw new RpcError(-32601, `Method not found: ${method}`);
    },
  });
  send({ jsonrpc: "2.0", id: "p1", method: "session/request_permission", params: { pick: "allow" } });
  send({ jsonrpc: "2.0", id: 7, method: "fs/read_text_file", params: { path: "/etc/passwd" } });
  await expect.poll(() => written.length).toBe(2);
  expect(written).toContainEqual({ jsonrpc: "2.0", id: "p1", result: { outcome: { outcome: "selected", optionId: "allow" } } });
  expect(written).toContainEqual({ jsonrpc: "2.0", id: 7, error: { code: -32601, message: "Method not found: fs/read_text_file" } });
});

test("with no handler, every request from the program is refused", async () => {
  const { written, send } = wire({ jsonrpcField: false });
  send({ id: 3, method: "item/tool/call", params: {} });
  await expect.poll(() => written.length).toBe(1);
  expect(written[0]).toMatchObject({ id: 3, error: { code: -32601 } });
});

test("lines that aren't JSON are skipped; a split line still parses", async () => {
  const { peer, written, fromProgram } = wire({ jsonrpcField: true });
  const answer = peer.request("x", {});
  await expect.poll(() => written.length).toBe(1);
  fromProgram.write("INFO starting up\r\n");
  fromProgram.write('{"jsonrpc":"2.0","id":1,');
  fromProgram.write('"result":{"ok":true}}\r\n');
  expect(await answer).toEqual({ ok: true });
});

test("a request waits no longer than its time limit, or its signal", async () => {
  const { peer } = wire({ jsonrpcField: true });
  await expect(peer.request("slow", {}, { timeoutMs: 100 })).rejects.toThrow(/didn't answer slow in time/);
  const controller = new AbortController();
  const pending = peer.request("slow", {}, { signal: controller.signal });
  controller.abort();
  await expect(pending).rejects.toThrow(/stopped/);
});

test("when the program closes its output, waiting requests fail at once", async () => {
  const { peer, fromProgram } = wire({ jsonrpcField: true });
  const pending = peer.request("session/prompt", {});
  fromProgram.end();
  await expect(pending).rejects.toThrow(/closed/);
  await expect(peer.request("later", {})).rejects.toThrow(/closed/);
});
