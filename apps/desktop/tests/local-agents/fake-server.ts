import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import type { BotFileTools, BotTool, BotToolAnswer, BotToolCall, DetectedAgent, LocalTurn, PermissionAnswer, PermissionAsk, TurnEvent, TurnFinish } from "../../src/local-agents/types";

export const TOKEN = "bdd_" + "f".repeat(43);

/** An answer as the server sends it: `park` only when it asks for that. */
type Answer<T> = T extends { park: boolean } ? Omit<T, "park" | "mayLeaveSite"> & { park?: boolean; mayLeaveSite?: boolean } : T;

/**
 * The desktop routes of the BotDesk API, in memory: queue turns, then see what the app reported,
 * sent and finished. Scripts decide permission answers; flags make it refuse, stop or fail.
 */
export class FakeDesktopServer {
  url = "";
  readonly reports: { appVersion: string; agents: DetectedAgent[] }[] = [];
  readonly batches = new Map<string, TurnEvent[][]>();
  readonly asks = new Map<string, { ask: PermissionAsk; wait: number }[]>();
  readonly finished = new Map<string, TurnFinish>();
  /** Questions the app withdrew, by turn: their request ids. */
  readonly withdrawn = new Map<string, string[]>();
  readonly taken: string[] = [];
  readonly authHeaders: string[] = [];
  readonly urls: string[] = [];
  /** Link codes that still work; each works once. */
  readonly linkCodes = new Set<string>();
  /** What computers said about themselves when they linked with a code. */
  readonly linked: { name: string; platform: string; appVersion: string }[] = [];
  /** Answers each permission call (or fails it with a status); by default "pending" twice, then allow. */
  permission: (ask: PermissionAsk, call: number) => Answer<PermissionAnswer> | { status: number; detail: string } = (_ask, call) => (call < 3 ? { decision: "pending", approvalId: "appr-1", message: null } : { decision: "allow", approvalId: "appr-1", message: null });
  /** The bot's tools for every turn; null is a server from before them (404). */
  tools: { tools: BotTool[]; instructions: string; fileTools?: BotFileTools | null; browser?: boolean; browserHolds?: boolean } | null = null;
  /** The files computers sent, as they came. */
  readonly sentFiles: { callId: string; path: string; data: Buffer }[] = [];
  /** Answers a file a computer sent. */
  sendFile: (path: string, times: number) => Answer<BotToolAnswer> | { status: number; detail: string } = (path) => ({ status: "done", text: `${path} is in the chat.`, isError: false });
  /** The files computers can get, by path. */
  readonly files = new Map<string, Buffer>();
  /** Answers each ask about a tool call (or fails it with a status); `times` counts the asks with the same callId. */
  toolCall: (call: BotToolCall, times: number, turnId: string) => Answer<BotToolAnswer> | { status: number; detail: string } = () => ({ status: "done", text: "Done.", isError: false });
  readonly toolCalls = new Map<string, { call: BotToolCall; wait: number }[]>();
  /** Tool calls the app withdrew, by turn: their call ids. */
  readonly withdrawnCalls = new Map<string, string[]>();
  /** Event types this server is too old for: a batch with one is refused whole (422). */
  readonly unknownEvents = new Set<TurnEvent["type"]>();
  refusedBatches = 0;
  /** A failure with a plan's limit it doesn't know is refused (422). */
  refusesLimits = false;
  /** Turns it gave up when it lost contact: only events take one up again, everything else answers 409. */
  readonly interrupted = new Set<string>();
  /** Turns whose next events call answers {stop: true}. */
  readonly stopping = new Set<string>();
  /** Turns that answer 409 (no longer working). */
  readonly gone = new Set<string>();
  unauthorized = false;
  /** Something in front of it answers everything with its own sign-in page. */
  signInPage = false;
  /** Everything it was sent with the token, as it came. */
  readonly bodies: string[] = [];
  /** The next n calls to `next` fail with 503. */
  failNext = 0;
  /** The next n batches of events fail with 503. */
  failEvents = 0;
  /** The next n withdrawals fail with 503. */
  failWithdraws = 0;
  /** The person who asked has left the organization: no tools and no questions for them (409 with this sentence), but the turn goes on. */
  leftOrganization: string | null = null;
  nextCalls = 0;

  private readonly queue: LocalTurn[] = [];
  private wakeups: (() => void)[] = [];
  private server: Server | null = null;

  async start(): Promise<this> {
    this.server = createServer((request, response) => void this.handle(request, response));
    await new Promise<void>((resolve) => this.server!.listen(0, "127.0.0.1", resolve));
    this.url = `http://127.0.0.1:${(this.server.address() as AddressInfo).port}`;
    return this;
  }

  stop(): Promise<void> {
    for (const wake of this.wakeups) wake();
    return new Promise((resolve) => {
      this.server?.closeAllConnections();
      this.server?.close(() => resolve());
    });
  }

  addTurn(turn: LocalTurn): void {
    this.queue.push(turn);
    const wakeups = this.wakeups;
    this.wakeups = [];
    for (const wake of wakeups) wake();
  }

  events(turnId: string): TurnEvent[] {
    return (this.batches.get(turnId) ?? []).flat();
  }

  private async handle(request: IncomingMessage, response: ServerResponse): Promise<void> {
    const url = new URL(request.url ?? "/", this.url);
    this.urls.push(url.pathname + url.search);
    this.authHeaders.push(String(request.headers.authorization));
    const json = (status: number, body?: unknown) => {
      if (body === undefined) return void response.writeHead(status).end();
      response.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify(body));
    };
    const path = url.pathname.replace(/^\/api\/v1/, "");
    if (request.method === "POST" && path === "/desktop/link") {
      const { code, ...computer } = (await readJson(request)) as { code: string; name: string; platform: string; appVersion: string };
      if (!this.linkCodes.delete(code)) return json(400, { detail: "This link code doesn't work." });
      this.linked.push(computer);
      this.unauthorized = false;
      return json(201, { desktop: { id: "desk-1", name: computer.name }, token: TOKEN });
    }
    if (this.signInPage) return void response.writeHead(401, { "content-type": "text/html" }).end("<h1>Sign in to go on</h1>");
    if (this.unauthorized || request.headers.authorization !== `Bearer ${TOKEN}`) return json(401, { detail: "This desktop isn't linked." });
    const sending = path.match(/^\/desktop\/turns\/([^/]+)\/files$/);
    if (sending && request.method === "POST") {
      const chunks: Buffer[] = [];
      for await (const chunk of request) chunks.push(chunk as Buffer);
      const [callId, name] = [url.searchParams.get("callId") ?? "", url.searchParams.get("path") ?? ""];
      this.sentFiles.push({ callId, path: name, data: Buffer.concat(chunks) });
      const answer = this.sendFile(name, this.sentFiles.length);
      if ("detail" in answer) return json(answer.status, { detail: answer.detail });
      return json(200, answer);
    }
    const body = await readJson(request);
    this.bodies.push(JSON.stringify(body));
    const wait = Number(url.searchParams.get("wait") ?? "0");

    if (request.method === "GET" && path === "/desktop") return json(200, { id: "desk-1", name: "Ali's PC" });
    if (request.method === "DELETE" && path === "/desktop") {
      this.unauthorized = true;
      return json(204);
    }
    if (request.method === "PUT" && path === "/desktop/agents") {
      this.reports.push(body as { appVersion: string; agents: DetectedAgent[] });
      return json(200, { id: "desk-1", name: "Ali's PC" });
    }
    if (request.method === "GET" && path === "/desktop/turns/next") {
      this.nextCalls++;
      if (this.failNext > 0) {
        this.failNext--;
        return json(503, { detail: "Busy" });
      }
      let clientLeft = false;
      if (this.queue.length === 0 && wait > 0) await new Promise<void>((resolve) => {
        const timer = setTimeout(resolve, wait * 1000);
        const wake = () => {
          clearTimeout(timer);
          resolve();
        };
        this.wakeups.push(wake);
        // A poll whose client has gone (a stopped runner) must not take a turn.
        response.once("close", () => {
          clientLeft = !response.writableEnded;
          wake();
        });
      });
      if (clientLeft) return;
      const turn = this.queue.shift();
      if (!turn) return json(204);
      this.taken.push(turn.id);
      return json(200, turn);
    }
    if (/\/withdraw$/.test(path) && this.failWithdraws > 0) {
      this.failWithdraws--;
      return json(503, { detail: "Busy" });
    }
    const withdraw = path.match(/^\/desktop\/turns\/([^/]+)\/permissions\/([^/]+)\/withdraw$/);
    if (withdraw && request.method === "POST") {
      const [, turnId, requestId] = withdraw;
      const why = (body as { why?: string } | null)?.why;
      this.withdrawn.set(turnId, [...(this.withdrawn.get(turnId) ?? []), `${decodeURIComponent(requestId)}${why ? ` (${why})` : ""}`]);
      return json(204);
    }
    const withdrawCall = path.match(/^\/desktop\/turns\/([^/]+)\/tool-calls\/([^/]+)\/withdraw$/);
    if (withdrawCall && request.method === "POST") {
      const [, turnId, callId] = withdrawCall;
      this.withdrawnCalls.set(turnId, [...(this.withdrawnCalls.get(turnId) ?? []), decodeURIComponent(callId)]);
      return json(204);
    }
    if (/^\/desktop\/turns\/[^/]+\/files\/fetch$/.test(path) && request.method === "POST") {
      const file = this.files.get((body as { path: string }).path);
      if (!file) return json(200, { status: "done", text: "There's no file called that in your folder.", isError: true });
      return void response.writeHead(200, { "content-type": "application/octet-stream" }).end(file);
    }
    const tools = path.match(/^\/desktop\/turns\/([^/]+)\/(tools|tool-calls)$/);
    if (tools && this.tools) {
      const [, turnId, route] = tools;
      if (this.gone.has(turnId) || this.interrupted.has(turnId)) return json(409, { detail: "This turn isn't working any more." });
      if (this.leftOrganization) return json(409, { detail: this.leftOrganization });
      if (route === "tools" && request.method === "GET") return json(200, this.tools);
      if (route === "tool-calls" && request.method === "POST") {
        const call = body as BotToolCall;
        const list = this.toolCalls.get(turnId) ?? [];
        list.push({ call, wait });
        this.toolCalls.set(turnId, list);
        const answer = this.toolCall(call, list.filter((asked) => asked.call.callId === call.callId).length, turnId);
        if ("detail" in answer) return json(answer.status, { detail: answer.detail });
        return json(200, answer.status === "done" ? { ...answer, waitingFor: null } : { ...answer, text: "", isError: false });
      }
    }
    const match = path.match(/^\/desktop\/turns\/([^/]+)\/(events|permissions|finish)$/);
    if (!match || request.method !== "POST") return json(404, { detail: "Not found" });
    const [, id, what] = match;
    if (what === "finish") {
      if (this.refusesLimits && (body as TurnFinish).limit) return json(422, { detail: "Unknown limit" });
      if (!this.finished.has(id)) this.finished.set(id, body as TurnFinish);
      return json(204);
    }
    if (this.gone.has(id)) return json(409, { detail: "This turn isn't working any more." });
    if (what === "events") {
      const { events } = body as { events: TurnEvent[] };
      if (this.failEvents > 0) {
        this.failEvents--;
        return json(503, { detail: "Busy" });
      }
      this.interrupted.delete(id);
      if (events.some((event) => this.unknownEvents.has(event.type))) {
        this.refusedBatches++;
        return json(422, { detail: "Input should be 'text', 'step' or 'status'" });
      }
      const list = this.batches.get(id) ?? [];
      list.push(events);
      this.batches.set(id, list);
      return json(200, { stop: this.stopping.has(id) });
    }
    if (this.interrupted.has(id)) return json(409, { detail: "This turn isn't working any more." });
    const asks = this.asks.get(id) ?? [];
    asks.push({ ask: body as PermissionAsk, wait });
    this.asks.set(id, asks);
    const answer = this.permission(body as PermissionAsk, asks.length);
    return "status" in answer ? json(answer.status, { detail: answer.detail }) : json(200, answer);
  }
}

function readJson(request: IncomingMessage): Promise<unknown> {
  return new Promise((resolve) => {
    let text = "";
    request.setEncoding("utf8");
    request.on("data", (chunk: string) => (text += chunk));
    request.on("end", () => {
      try {
        resolve(text ? JSON.parse(text) : null);
      } catch {
        resolve(null);
      }
    });
  });
}
