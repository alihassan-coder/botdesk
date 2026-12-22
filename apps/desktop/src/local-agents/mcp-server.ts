/*
 * A tiny MCP server on 127.0.0.1 for one local turn. It serves one or more endpoints (Claude Code's
 * permission tool, the bot's own tools), each under its own secret path, on one random port.
 *
 * Streamable HTTP, the small part these agents need: POST only (GET and DELETE answer 405) and JSON
 * answers. A `tools/call` may wait for a person, possibly for many minutes, so when the client accepts
 * it, that one answer comes as server-sent events. Every 15 s it gets a comment, which keeps HTTP
 * clients from giving up on a quiet connection, and a `notifications/progress` when the client asked
 * for one: Claude Code ends a call after 5 minutes without it, and a comment doesn't count.
 */
import { randomBytes } from "node:crypto";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";

export interface McpTool {
  name: string;
  title?: string;
  description: string;
  inputSchema: Record<string, unknown>;
  annotations?: Record<string, unknown>;
}

export interface McpAnswer {
  text: string;
  isError?: boolean;
}

export interface McpEndpoint {
  tools: McpTool[];
  /**
   * Null for a tool it doesn't have, or arguments it can't use. `cancelled` aborts when the caller stops
   * waiting before the answer; its reason is DROPPED when only the connection went away. `request` is the
   * same when a client sends the same request again ("" when it can't be told).
   */
  call(name: string, args: unknown, cancelled: AbortSignal, request: string): Promise<McpAnswer> | null;
}

export interface McpServer<Name extends string> {
  /** http://127.0.0.1:<port>/mcp/<secret>, one per endpoint. */
  urls: Record<Name, string>;
  close(): Promise<void>;
}

/** Why a call was cancelled: its connection went away, without the client calling it off. It may come back. */
export const DROPPED = "dropped";

const MAX_BODY = 1024 * 1024;
const PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];

type JsonRpcId = string | number;

/** One key for an id sent as 7 or "7": the cancel notification may not use the request's own type. */
const idKey = (session: string, id: unknown): string => `${session}\n${typeof id === "string" || typeof id === "number" ? String(id) : ""}`;

export async function startMcpServer<Name extends string>(endpoints: Record<Name, McpEndpoint>, { keepAliveMs = 15_000 } = {}): Promise<McpServer<Name>> {
  const byPath = new Map<string, McpEndpoint>();
  const paths = {} as Record<Name, string>;
  for (const name of Object.keys(endpoints) as Name[]) {
    paths[name] = `/mcp/${randomBytes(24).toString("base64url")}`;
    byPath.set(paths[name], endpoints[name]);
  }
  const open = new Set<ServerResponse>();
  /** Calls still waiting for BotDesk, so a cancel can withdraw one. Ids are only unique within a session. */
  const waiting = new Map<string, AbortController>();
  let port = 0;

  const server = createServer((request, response) => {
    open.add(response);
    response.on("close", () => open.delete(response));
    void handle(request, response).catch(() => {
      if (!response.headersSent) response.writeHead(500).end();
      else response.end();
    });
  });

  async function handle(request: IncomingMessage, response: ServerResponse): Promise<void> {
    // Only this turn's agent knows the path; the Host check keeps DNS-rebinding pages out, and pages send an
    // Origin. The query doesn't count: OpenCode adds its own (`?codemode=false`).
    const endpoint = byPath.get((request.url ?? "").split("?")[0]);
    const host = request.headers.host ?? "";
    if (!endpoint || (host !== `127.0.0.1:${port}` && host !== `localhost:${port}`) || request.headers.origin) {
      return void response.writeHead(404).end();
    }
    if (request.method !== "POST") return void response.writeHead(405, { allow: "POST" }).end();
    const body = await readBody(request);
    let message: unknown;
    try {
      message = JSON.parse(body);
    } catch {
      return json(response, 400, { jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } });
    }
    if (typeof message !== "object" || message === null || Array.isArray(message)) {
      return json(response, 400, { jsonrpc: "2.0", id: null, error: { code: -32600, message: "Invalid request" } });
    }
    const { id, method, params } = message as { id?: JsonRpcId; method?: unknown; params?: unknown };
    const session = String(request.headers["mcp-session-id"] ?? "");
    if (typeof method !== "string") return void response.writeHead(202).end(); // an answer to us: we never ask
    if (id === undefined || id === null) {
      // A notification. MCP's way to call off a request is `notifications/cancelled`: the call it names is withdrawn.
      if (method === "notifications/cancelled") waiting.get(idKey(session, (params as { requestId?: unknown } | undefined)?.requestId))?.abort();
      return void response.writeHead(202).end();
    }
    const reply = (result: unknown, headers: Record<string, string> = {}) => json(response, 200, { jsonrpc: "2.0", id, result }, headers);
    const fail = (code: number, text: string) => json(response, 200, { jsonrpc: "2.0", id, error: { code, message: text } });

    switch (method) {
      case "initialize": {
        const asked = (params as { protocolVersion?: unknown } | undefined)?.protocolVersion;
        const protocolVersion = typeof asked === "string" && PROTOCOL_VERSIONS.includes(asked) ? asked : PROTOCOL_VERSIONS[1];
        // The session id only tells two connections of one agent apart (a sub-agent can open its own).
        return reply({ protocolVersion, capabilities: { tools: {} }, serverInfo: { name: "botdesk", version: "1" } }, { "mcp-session-id": randomBytes(12).toString("hex") });
      }
      case "ping":
        return reply({});
      case "tools/list":
        return reply({ tools: endpoint.tools });
      case "tools/call": {
        const { name, arguments: args, _meta } = (params ?? {}) as { name?: unknown; arguments?: unknown; _meta?: { progressToken?: unknown } };
        const cancelled = new AbortController();
        const answer = typeof name === "string" ? endpoint.call(name, args, cancelled.signal, session && idKey(session, id)) : null;
        if (!answer) return fail(-32602, "Unknown tool or bad arguments");
        return callTool(request, response, { id, key: idKey(session, id), progressToken: _meta?.progressToken, cancelled, answer });
      }
      default:
        return fail(-32601, `Method not found: ${method}`);
    }
  }

  async function callTool(
    request: IncomingMessage,
    response: ServerResponse,
    { id, key, progressToken, cancelled, answer }: { id: JsonRpcId; key: string; progressToken: unknown; cancelled: AbortController; answer: Promise<McpAnswer> },
  ): Promise<void> {
    const streaming = (request.headers.accept ?? "").includes("text/event-stream");
    const send = (message: unknown) => `event: message\ndata: ${JSON.stringify(message)}\n\n`;
    let keepAlive: NodeJS.Timeout | undefined;
    if (streaming) {
      response.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache", connection: "keep-alive" });
      response.write(": waiting for BotDesk\n\n");
      const wantsProgress = typeof progressToken === "string" || typeof progressToken === "number";
      let progress = 0;
      keepAlive = setInterval(() => {
        response.write(": still waiting\n\n");
        if (wantsProgress) response.write(send({ jsonrpc: "2.0", method: "notifications/progress", params: { progressToken, progress: ++progress, message: "Waiting for BotDesk" } }));
      }, keepAliveMs);
    }
    const hungUp = () => {
      if (!response.writableEnded) cancelled.abort(DROPPED);
    };
    response.once("close", hungUp);
    waiting.set(key, cancelled);
    let result: McpAnswer;
    try {
      result = await answer;
    } catch {
      result = { text: "The turn was stopped.", isError: true };
    } finally {
      clearInterval(keepAlive);
      response.off("close", hungUp);
      if (waiting.get(key) === cancelled) waiting.delete(key);
    }
    const message = { jsonrpc: "2.0", id, result: { content: [{ type: "text", text: result.text }], ...(result.isError ? { isError: true } : {}) } };
    if (response.writableEnded || response.destroyed) return;
    if (streaming) response.end(send(message));
    else json(response, 200, message);
  }

  // Node closes a connection that's quiet for 5 seconds, about as long as a model thinks before its first call.
  // An agent that reuses it at that moment loses the call. This server only lives for one turn: it keeps them open.
  server.keepAliveTimeout = 0;
  await new Promise<void>((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => resolve());
  });
  port = (server.address() as AddressInfo).port;

  const urls = {} as Record<Name, string>;
  for (const name of Object.keys(paths) as Name[]) urls[name] = `http://127.0.0.1:${port}${paths[name]}`;
  return {
    urls,
    close: () =>
      new Promise<void>((resolve) => {
        for (const response of open) response.destroy();
        server.close(() => resolve());
        server.closeAllConnections?.();
      }),
  };
}

function json(response: ServerResponse, status: number, body: unknown, headers: Record<string, string> = {}): void {
  response.writeHead(status, { "content-type": "application/json", ...headers }).end(JSON.stringify(body));
}

function readBody(request: IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks: Buffer[] = [];
    request.on("data", (chunk: Buffer) => {
      size += chunk.length;
      if (size > MAX_BODY) {
        reject(new Error("Too large"));
        request.destroy();
      } else chunks.push(chunk);
    });
    request.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    request.on("error", reject);
  });
}
