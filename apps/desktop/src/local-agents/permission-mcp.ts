/*
 * A tiny MCP server on 127.0.0.1 for one Claude Code turn: its one tool, `permission`, is Claude
 * Code's permission prompt tool (`--permission-prompt-tool mcp__botdesk__permission`). Each question
 * goes to BotDesk's server, which decides it with the bot's security level, and the answer goes back.
 *
 * Streamable HTTP, the small part Claude Code needs: POST only (GET and DELETE answer 405), JSON
 * answers, a random port and a secret path. A `tools/call` waits for a person, possibly for many
 * minutes, so when the client accepts it, that one answer comes as a server-sent event with a
 * comment every 15 s, which keeps HTTP clients from giving up on a quiet connection.
 */
import { randomBytes } from "node:crypto";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";

/** What Claude Code sends to the permission tool. */
export interface PermissionRequest {
  tool_name: string;
  input: Record<string, unknown>;
  tool_use_id?: string;
}

/** What the tool answers, as JSON text (the Agent SDK's PermissionResult shape). */
export type PermissionResult = { behavior: "allow"; updatedInput: Record<string, unknown> } | { behavior: "deny"; message: string };

export interface PermissionServer {
  /** http://127.0.0.1:<port>/mcp/<secret> */
  url: string;
  close(): Promise<void>;
}

export const PERMISSION_TOOL = "permission";
const MAX_BODY = 1024 * 1024;
const PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];

const TOOL = {
  name: PERMISSION_TOOL,
  description: "Asks BotDesk whether a tool call may run. BotDesk decides with the bot's security level, or asks a person.",
  inputSchema: {
    type: "object",
    properties: {
      tool_name: { type: "string", description: "The tool that wants to run." },
      input: { type: "object", description: "The tool's input." },
      tool_use_id: { type: "string" },
    },
    required: ["tool_name", "input"],
  },
};

type JsonRpcId = string | number;

/** One key for an id sent as 7 or "7": the cancel notification may not use the request's own type. */
const idKey = (id: unknown): string => (typeof id === "string" || typeof id === "number" ? String(id) : "");

/** `decide`'s signal aborts when the caller hangs up before the answer (it stopped waiting). */
export async function startPermissionServer(
  decide: (request: PermissionRequest, withdrawn: AbortSignal) => Promise<PermissionResult>,
  { keepAliveMs = 15_000 } = {},
): Promise<PermissionServer> {
  const secret = randomBytes(24).toString("base64url");
  const path = `/mcp/${secret}`;
  const open = new Set<ServerResponse>();
  /** Questions still waiting for BotDesk, by their JSON-RPC id, so a cancel can withdraw one. */
  const asking = new Map<string, AbortController>();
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
    // Only this turn's Claude Code knows the path; the Host check keeps DNS-rebinding pages out, and pages send an Origin.
    const host = request.headers.host ?? "";
    if (request.url !== path || (host !== `127.0.0.1:${port}` && host !== `localhost:${port}`) || request.headers.origin) {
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
    if (typeof method !== "string") return void response.writeHead(202).end(); // an answer to us: we never ask
    if (id === undefined || id === null) {
      // A notification. MCP's way to call off a request is `notifications/cancelled` (a dropped
      // connection doesn't count as one): the question it names is withdrawn.
      if (method === "notifications/cancelled") asking.get(idKey((params as { requestId?: unknown } | undefined)?.requestId))?.abort();
      return void response.writeHead(202).end();
    }
    const reply = (result: unknown) => json(response, 200, { jsonrpc: "2.0", id, result });
    const fail = (code: number, text: string) => json(response, 200, { jsonrpc: "2.0", id, error: { code, message: text } });

    switch (method) {
      case "initialize": {
        const asked = (params as { protocolVersion?: unknown } | undefined)?.protocolVersion;
        const protocolVersion = typeof asked === "string" && PROTOCOL_VERSIONS.includes(asked) ? asked : PROTOCOL_VERSIONS[1];
        return reply({ protocolVersion, capabilities: { tools: {} }, serverInfo: { name: "botdesk", version: "1" } });
      }
      case "ping":
        return reply({});
      case "tools/list":
        return reply({ tools: [TOOL] });
      case "tools/call":
        return callTool(request, response, id, params);
      default:
        return fail(-32601, `Method not found: ${method}`);
    }
  }

  async function callTool(request: IncomingMessage, response: ServerResponse, id: JsonRpcId, params: unknown): Promise<void> {
    const { name, arguments: args } = (params ?? {}) as { name?: unknown; arguments?: unknown };
    const parsed = name === PERMISSION_TOOL ? parsePermissionRequest(args) : null;
    if (!parsed) return json(response, 200, { jsonrpc: "2.0", id, error: { code: -32602, message: "Unknown tool or bad arguments" } });

    const streaming = (request.headers.accept ?? "").includes("text/event-stream");
    let keepAlive: NodeJS.Timeout | undefined;
    if (streaming) {
      response.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache", connection: "keep-alive" });
      response.write(": waiting for BotDesk\n\n");
      keepAlive = setInterval(() => response.write(": still waiting\n\n"), keepAliveMs);
    }
    const withdrawn = new AbortController();
    const hungUp = () => {
      if (!response.writableEnded) withdrawn.abort();
    };
    response.once("close", hungUp);
    const key = idKey(id);
    asking.set(key, withdrawn);
    let result: PermissionResult;
    try {
      result = await decide(parsed, withdrawn.signal);
    } catch {
      result = { behavior: "deny", message: "The turn was stopped." };
    } finally {
      clearInterval(keepAlive);
      response.off("close", hungUp);
      if (asking.get(key) === withdrawn) asking.delete(key);
    }
    const answer = { jsonrpc: "2.0", id, result: { content: [{ type: "text", text: JSON.stringify(result) }] } };
    if (response.writableEnded || response.destroyed) return;
    if (streaming) response.end(`event: message\ndata: ${JSON.stringify(answer)}\n\n`);
    else json(response, 200, answer);
  }

  await new Promise<void>((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => resolve());
  });
  port = (server.address() as AddressInfo).port;

  return {
    url: `http://127.0.0.1:${port}${path}`,
    close: () =>
      new Promise<void>((resolve) => {
        for (const response of open) response.destroy();
        server.close(() => resolve());
        server.closeAllConnections?.();
      }),
  };
}

function parsePermissionRequest(args: unknown): PermissionRequest | null {
  if (typeof args !== "object" || args === null) return null;
  const { tool_name, input, tool_use_id } = args as Record<string, unknown>;
  if (typeof tool_name !== "string" || !tool_name || tool_name.length > 200) return null;
  const toolInput = typeof input === "object" && input !== null && !Array.isArray(input) ? (input as Record<string, unknown>) : {};
  return { tool_name, input: toolInput, ...(typeof tool_use_id === "string" ? { tool_use_id } : {}) };
}

function json(response: ServerResponse, status: number, body: unknown): void {
  response.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify(body));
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
