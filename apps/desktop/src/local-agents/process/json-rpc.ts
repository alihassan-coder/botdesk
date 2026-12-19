/*
 * A newline-delimited JSON-RPC peer over a program's stdin and stdout: our requests and their
 * answers, notifications both ways, and the program's own requests to us. The Agent Client
 * Protocol sends `"jsonrpc": "2.0"`; codex app-server leaves the field out.
 */
import type { Readable, Writable } from "node:stream";
import { readLines } from "./lines";

export class RpcError extends Error {
  constructor(
    readonly code: number,
    message: string,
    readonly data?: unknown,
  ) {
    super(message);
    this.name = "RpcError";
  }
}

export const METHOD_NOT_FOUND = -32601;

export interface PeerOptions {
  /** The program's stdout. */
  input: Readable;
  /** The program's stdin. */
  output: Writable;
  jsonrpcField: boolean;
  onNotification?: (method: string, params: unknown) => void;
  /** Answers the program's requests; throw RpcError to answer with an error. Missing: every request is refused. */
  /** `id` is the request's own id, which a later notification may name (Codex's `serverRequest/resolved`). */
  onRequest?: (method: string, params: unknown, id: string | number) => Promise<unknown>;
}

interface Pending {
  method: string;
  resolve: (value: unknown) => void;
  reject: (error: Error) => void;
  cleanup: () => void;
}

export class JsonRpcPeer {
  private nextId = 1;
  private readonly pending = new Map<number, Pending>();
  private closed: Error | null = null;

  constructor(private readonly options: PeerOptions) {
    readLines(options.input, (line) => this.handleLine(line));
    options.input.on("end", () => this.close("The program closed its connection."));
    options.input.on("close", () => this.close("The program closed its connection."));
    options.input.on("error", () => this.close("The program closed its connection."));
  }

  request<T = unknown>(method: string, params: unknown, { timeoutMs, signal }: { timeoutMs?: number; signal?: AbortSignal } = {}): Promise<T> {
    if (this.closed) return Promise.reject(this.closed);
    if (signal?.aborted) return Promise.reject(new Error(`The turn was stopped before ${method} answered.`));
    const id = this.nextId++;
    return new Promise<T>((resolve, reject) => {
      let timer: NodeJS.Timeout | undefined;
      const onAbort = () => this.settle(id, new Error(`The turn was stopped before ${method} answered.`));
      const cleanup = () => {
        if (timer) clearTimeout(timer);
        signal?.removeEventListener("abort", onAbort);
      };
      this.pending.set(id, { method, resolve: resolve as (value: unknown) => void, reject, cleanup });
      if (timeoutMs !== undefined) timer = setTimeout(() => this.settle(id, new Error(`The program didn't answer ${method} in time.`)), timeoutMs);
      signal?.addEventListener("abort", onAbort, { once: true });
      this.write({ id, method, ...(params === undefined ? {} : { params }) });
    });
  }

  notify(method: string, params: unknown): void {
    if (this.closed) return;
    this.write({ method, ...(params === undefined ? {} : { params }) });
  }

  /** Fails every waiting request; later requests fail at once. */
  close(reason: string): void {
    if (this.closed) return;
    this.closed = new Error(reason);
    for (const id of [...this.pending.keys()]) this.settle(id, this.closed);
  }

  private settle(id: number, outcome: Error | { result: unknown }): void {
    const waiting = this.pending.get(id);
    if (!waiting) return;
    this.pending.delete(id);
    waiting.cleanup();
    if (outcome instanceof Error) waiting.reject(outcome);
    else waiting.resolve(outcome.result);
  }

  private write(message: Record<string, unknown>): void {
    const framed = this.options.jsonrpcField ? { jsonrpc: "2.0", ...message } : message;
    this.options.output.write(`${JSON.stringify(framed)}\n`);
  }

  private handleLine(line: string): void {
    let message: unknown;
    try {
      message = JSON.parse(line);
    } catch {
      return; // a log line on stdout
    }
    if (typeof message !== "object" || message === null || Array.isArray(message)) return;
    const { id, method, params, result, error } = message as Record<string, unknown>;
    if (typeof method === "string") {
      if (id === undefined || id === null) this.options.onNotification?.(method, params);
      else if (typeof id === "string" || typeof id === "number") void this.answer(id, method, params);
      return;
    }
    if (typeof id !== "number") return;
    if (error && typeof error === "object") {
      const { code, message: text, data } = error as Record<string, unknown>;
      this.settle(id, new RpcError(typeof code === "number" ? code : -32603, typeof text === "string" ? text : "The program answered with an error.", data));
    } else {
      this.settle(id, { result });
    }
  }

  private async answer(id: string | number, method: string, params: unknown): Promise<void> {
    try {
      if (!this.options.onRequest) throw new RpcError(METHOD_NOT_FOUND, `Method not found: ${method}`);
      const result = await this.options.onRequest(method, params, id);
      if (!this.closed) this.write({ id, result: result ?? null });
    } catch (error) {
      if (this.closed) return;
      const rpc = error instanceof RpcError ? error : new RpcError(-32603, error instanceof Error ? error.message : "Internal error");
      this.write({ id, error: { code: rpc.code, message: rpc.message } });
    }
  }
}
