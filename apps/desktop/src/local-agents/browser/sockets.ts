/*
 * What pages say over an open line (a WebSocket) in the bots' browser (ADR 0064). It isn't a request, so Chrome can't hold
 * it; a script that's in every page and worker before their own does. It keeps the browser's own way to send to itself, and
 * each message waits there until this app lets it go, as a request does. Other lines that can't be read are closed, and
 * so are ways to send something once the page is gone.
 */
import { randomBytes } from "node:crypto";
import type { PageRequest } from "./sending";

export const MESSAGE = "MESSAGE";
type Send = (method: string, params: Record<string, unknown>, session: string) => Promise<Record<string, unknown>>;

/**
 * `secret`: what the app knows the script by; a page can write to the console too. All it needs later it takes at the
 * beginning, before a page can put something else in its place, and what's sent is what the app got to see: it comes back
 * from there.
 */
const script = (secret: string): string => `(() => {
  const secret = ${JSON.stringify(secret)};
  const { Blob, ArrayBuffer, Uint8Array, Map, String, atob, btoa } = globalThis;
  const { apply, getOwnPropertyDescriptor, getPrototypeOf } = Reflect;
  const getter = (of, name) => { const { get } = getOwnPropertyDescriptor(of, name); return (each) => apply(get, each, []); };
  const way = (of, name) => { const does = of[name]; return (each, ...args) => apply(does, each, args); };
  const tell = console.debug.bind(console, secret);
  const [stateOf, addressOf, sizeOf] = [getter(WebSocket.prototype, 'readyState'), getter(WebSocket.prototype, 'url'), getter(getPrototypeOf(Uint8Array.prototype), 'length')];
  const [bytesOf, then, codeAt] = [way(Blob.prototype, 'arrayBuffer'), way(Promise.prototype, 'then'), way(String.prototype, 'charCodeAt')];
  const [get, set, remove] = ['get', 'set', 'delete'].map((name) => way(Map.prototype, name));
  const { fromCharCode } = String;
  const { isView } = ArrayBuffer;
  const { origin } = globalThis.location;
  const held = new Map();
  let last = 0;
  const packed = (bytes) => { let text = ''; for (let at = 0; at < sizeOf(bytes); at++) text += fromCharCode(bytes[at]); return btoa(text); };
  const guards = (its) => {
    delete its.WebTransport;
    delete its.WebSocketStream;
    delete its.fetchLater; // where the browser has it all the same, under another name of the feature
    delete its.ServiceWorkerRegistration?.prototype.backgroundFetch;
    if (its.RTCDataChannel) its.RTCDataChannel.prototype.send = function send() {};
    const native = its.WebSocket.prototype.send;
    try { if (native(secret, secret) === secret) return; } catch {} // it's in there already
    const holds = (socket, isText, text) => { set(held, ++last, { socket, native }); tell('sends', last, addressOf(socket), origin, isText, text); };
    its.WebSocket.prototype.send = function (data) {
      if (data === secret && arguments[1] === secret) return secret;
      // Before it's open this throws, and afterwards it says nothing to anyone: both as ever.
      if (stateOf(this) !== 1) return apply(native, this, [data]);
      if (data instanceof Blob) return void then(bytesOf(data), (bytes) => holds(this, false, packed(new Uint8Array(bytes))));
      if (data instanceof ArrayBuffer) return holds(this, false, packed(new Uint8Array(data)));
      if (isView(data)) return holds(this, false, packed(new Uint8Array(data.buffer, data.byteOffset, data.byteLength)));
      holds(this, true, String(data));
    };
  };
  guards(globalThis);
  // A window it opens is there for the page before this is in it.
  for (const of of [globalThis, globalThis.Document?.prototype]) {
    const opens = of?.open;
    if (opens) of.open = { open(...args) { const its = apply(opens, this, args); try { guards(its); } catch {} return its; } }.open;
  }
  const go = (number, isText, text) => {
    const { socket, native } = get(held, number) ?? {};
    remove(held, number);
    if (!socket || stateOf(socket) !== 1) return false;
    if (isText) return apply(native, socket, [text]), true;
    const raw = atob(text);
    const bytes = new Uint8Array(raw.length);
    for (let at = 0; at < raw.length; at++) bytes[at] = codeAt(raw, at);
    return apply(native, socket, [bytes]), true;
  };
  tell('here', { go, drop: (number) => remove(held, number) });
})()`;

interface Held {
  session: string;
  way: string;
  /** Its number there, whether it's text, and what's in it: in base64 when it isn't. */
  said: [number, boolean, string];
}

export class Sockets {
  private readonly secret = randomBytes(16).toString("hex");
  /** The way back into each page and worker, by session and what Chrome calls the world there. */
  private readonly ways = new Map<string, string>();
  private readonly held = new Map<string, Held>();
  private readonly sessions = new Set<string>();
  private readonly starting = new Map<string, () => void>();

  constructor(
    private readonly send: Send,
    /** Something waits: it has to let it go or refuse it. */
    private readonly says: (id: string, request: PageRequest, session: string) => void,
  ) {}

  /** In a tab, or a window in it with a process of its own: also in every page that comes there. */
  async intoPages(session: string): Promise<void> {
    this.sessions.add(session);
    await Promise.all([this.send("Runtime.enable", {}, session), this.send("Page.addScriptToEvaluateOnNewDocument", { source: script(this.secret), runImmediately: true }, session)]);
  }

  /** In a worker that hasn't begun, and lets it: it's in there before the first thing the worker does. If it can't be, the worker does nothing. */
  async intoWorker(session: string): Promise<void> {
    this.sessions.add(session);
    const begins = new Promise<void>((resolve) => this.starting.set(session, resolve));
    await Promise.all(["Runtime.enable", "Debugger.enable", "Debugger.pause", "Runtime.runIfWaitingForDebugger"].map((method) => this.send(method, {}, session)));
    await begins;
    const { exceptionDetails } = await this.send("Runtime.evaluate", { expression: script(this.secret) }, session);
    if (!exceptionDetails) await this.send("Debugger.disable", {}, session);
  }

  /** The debugger stopped it: at the first thing it does. */
  began(session: string): void {
    this.starting.get(session)?.();
    this.starting.delete(session);
  }

  heard(params: Record<string, unknown>, session: string): void {
    const { args, executionContextId } = params as { args: { value?: unknown; objectId?: string }[]; executionContextId: number };
    if (args[0]?.value !== this.secret || !this.sessions.has(session)) return;
    const way = `${session} ${executionContextId}`;
    if (args[1]?.value === "here") return void this.ways.set(way, String(args[2]?.objectId));
    const [number, url, origin, isText, text] = args.slice(2).map(({ value }) => value) as [number, string, string, boolean, string];
    const id = `${way} ${number}`;
    this.held.set(id, { session, way, said: [number, isText, text] });
    this.says(id, { method: MESSAGE, url, headers: { origin }, hasPostData: true, postDataEntries: [{ bytes: isText ? Buffer.from(text, "utf8").toString("base64") : text }] }, session);
  }

  has(id: string): boolean {
    return this.held.has(id);
  }

  /** Whether it was sent: false when the line is closed by now. */
  goes(id: string): Promise<boolean> {
    return this.answer(id, "go");
  }

  drops(id: string): void {
    void this.answer(id, "drop");
  }

  private async answer(id: string, how: "go" | "drop"): Promise<boolean> {
    const each = this.held.get(id);
    this.held.delete(id);
    if (!each) return false;
    try {
      const args = (how === "go" ? each.said : each.said.slice(0, 1)).map((value) => ({ value }));
      const { result } = (await this.send("Runtime.callFunctionOn", { objectId: this.ways.get(each.way), functionDeclaration: `function (...args) { return this.${how}(...args); }`, arguments: args, returnByValue: true }, each.session)) as { result?: { value?: unknown } };
      return result?.value === true;
    } catch {
      return false; // the page is gone, and its lines with it
    }
  }
}
