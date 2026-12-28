/*
 * The Chrome, Edge or other Chromium browser that's on this computer, started for the bots with a profile of its own
 * (ADR 0058): the person's own windows, history and sign-ins aren't in it. Spoken to over a pipe that only this
 * process holds, never a port: with a port any program here could use the sites the person signed in to.
 */
import { spawn, type ChildProcess } from "node:child_process";
import { randomUUID } from "node:crypto";
import { existsSync } from "node:fs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { delimiter, join } from "node:path";
import type { Readable, Writable } from "node:stream";
import type { PageRequest } from "./sending";
import { Sockets } from "./sockets";

export type CdpEvent = { method: string; params: Record<string, unknown>; sessionId?: string };

/** A tab that was just opened. It stands still until it's let go, so that whoever takes it is there before its first page. */
export interface NewTab {
  target: string;
  session: string;
  /** The tab whose page opened it, also when that cut the tie (`noopener`); "" for one the person opened. */
  opener: string;
}

/** What a tab, a window in it or a worker wants to send or get, before it leaves the browser: a request, or a message on an open line. It waits until it's let go or refused. */
export interface Paused {
  id: string;
  request: PageRequest;
  /** The tab it's from; "" when it's from a worker that isn't any tab's own. */
  tab: string;
  frame: string;
  /** It's for a page. */
  isPage: boolean;
  type: string;
  /** The request that was sent on to here; "" when it's a new one. */
  before: string;
  /** What Chrome calls it when it tells how it went; "" for a message. */
  network: string;
}

export interface Taker {
  /** Whether it takes a new tab, and then lets it go itself (`letGo`). */
  takesTab(tab: NewTab): boolean;
  /** One nobody takes: the person's own. It stands still until this has answered. */
  leftOver?(tab: NewTab): void;
  /** A window of another site in a tab, with a process of its own. It stands still until this has answered. */
  meets(tab: string, session: string): void;
  /** How much a request is its own: 0 for not at all. The one it's most of has to let it go or refuse it. */
  claims(paused: Paused): number;
  takesRequest(paused: Paused): void;
}

const ANSWER_MS = 20_000;
const START_MS = 30_000;
const CLOSE_MS = 5_000;
/** How long after a tab closed something of it may still come. */
const GONE_MS = 60_000;

/**
 * Chrome fetches pages ahead when a page asks for that (speculation rules), and those requests can't be held. It has no
 * switch for it at its start: it's the setting "Preload pages", in the profile.
 */
async function loadsNothingAhead(profile: string): Promise<void> {
  const file = join(profile, "Default", "Preferences");
  await mkdir(join(profile, "Default"), { recursive: true });
  const settings = await readFile(file, "utf8").then((text) => JSON.parse(text) as Record<string, Record<string, unknown>>).catch(() => ({}) as Record<string, Record<string, unknown>>);
  if (settings.net?.network_prediction_options === 2) return;
  await writeFile(file, JSON.stringify({ ...settings, net: { ...settings.net, network_prediction_options: 2 } }));
}

/** The browser to use, the most common first; null when there's none. */
export function findBrowser(platform = process.platform, env: NodeJS.ProcessEnv = process.env, exists: (path: string) => boolean = existsSync): string | null {
  return candidates(platform, env).find(exists) ?? null;
}

function candidates(platform: NodeJS.Platform, env: NodeJS.ProcessEnv): string[] {
  if (platform === "win32") {
    const roots = [env.PROGRAMFILES, env["PROGRAMFILES(X86)"], env.LOCALAPPDATA].filter((root): root is string => Boolean(root));
    const programs = ["Google\\Chrome\\Application\\chrome.exe", "Microsoft\\Edge\\Application\\msedge.exe", "BraveSoftware\\Brave-Browser\\Application\\brave.exe", "Chromium\\Application\\chrome.exe"];
    return programs.flatMap((program) => roots.map((root) => `${root}\\${program}`));
  }
  if (platform === "darwin") {
    const programs = ["Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"];
    return programs.flatMap((name) => ["/Applications", `${env.HOME ?? ""}/Applications`].map((root) => `${root}/${name}.app/Contents/MacOS/${name}`));
  }
  const folders = (env.PATH ?? "").split(delimiter).filter(Boolean);
  return ["google-chrome-stable", "google-chrome", "microsoft-edge-stable", "microsoft-edge", "brave-browser", "chromium", "chromium-browser"].flatMap((name) => folders.map((folder) => join(folder, name)));
}

/** A person can see a window here: a Linux server without a desktop has nobody to sign in. */
export function hasScreen(platform = process.platform, env: NodeJS.ProcessEnv = process.env): boolean {
  return platform !== "linux" || Boolean(env.DISPLAY || env.WAYLAND_DISPLAY);
}

interface Attached {
  sessionId: string;
  targetInfo: { targetId: string; type: string; url: string; openerId?: string };
  waitingForDebugger: boolean;
}

/**
 * Ends this very process (its number, and when it began) once the app is gone, and not a moment after: it has the ends of
 * the pipes the app talks to it by, so Chrome doesn't notice before.
 */
const KEEPER = `began=$(ps -o lstart= -p "$1") && [ -n "$began" ] || exit 1
echo kept
read -r _
[ "$(ps -o lstart= -p "$1")" = "$began" ] && kill -9 "$1"`;

/**
 * What sends by itself, past everything that could hold it: Chrome's own requests aren't any page's. Found by letting a page
 * try each while all it wanted to send was refused (Chrome 159). Reports of errors carry whatever address a page makes up.
 */
const OFF = "BackgroundFetch,PeriodicBackgroundSync,FetchLaterAPI,Reporting,NetworkErrorLogging,FedCm,WebIdentityDigitalCredentials,WebPayments,PrivateStateTokens";

export class Chrome {
  private readonly pending = new Map<number, { resolve(result: Record<string, unknown>): void; reject(error: Error): void; timer: NodeJS.Timeout }>();
  private readonly listeners = new Set<(event: CdpEvent) => void>();
  private readonly takers = new Set<Taker>();
  /** Tabs of the person's from before anyone here wanted to know: the one the browser starts with. */
  private readonly nobodys: NewTab[] = [];
  /** The tab each frame and each session is in. */
  private readonly frames = new Map<string, string>();
  /** The same of frames that just went away: what a page sends as it closes comes after that. */
  private readonly gone = new Map<string, string>();
  private readonly sessions = new Map<string, string>();
  private readonly sockets = new Sockets(
    (method, params, session) => this.send(method, params, session),
    (id, request, session) => this.offers({ id, request, tab: this.tabOf(session), frame: "", isPage: false, type: "WebSocket", before: "", network: "" }),
  );
  /** How a tab the app opens is told from one of the person's as it arrives. */
  private readonly fresh = `about:blank#${randomUUID()}`;
  private next = 1;
  private left = "";
  closed = false;

  private constructor(
    private readonly child: ChildProcess,
    private readonly out: Writable,
    from: Readable,
  ) {
    from.setEncoding("utf8");
    from.on("data", (chunk: string) => this.read(chunk));
    const gone = () => this.end();
    child.once("exit", gone);
    child.once("error", gone);
    from.once("close", gone);
    out.on("error", gone);
  }

  /** `args`: more of Chrome's own, for tests. */
  static async start(program: string, profile: string, { headless = false, args: more = [] as string[] } = {}): Promise<Chrome> {
    await loadsNothingAhead(profile);
    const args = [
      "--remote-debugging-pipe",
      `--user-data-dir=${profile}`,
      "--no-first-run",
      "--no-default-browser-check",
      "--hide-crash-restore-bubble",
      // It works while its window is behind others or put away.
      "--disable-background-timer-throttling",
      "--disable-backgrounding-occluded-windows",
      "--disable-renderer-backgrounding",
      // Going back loads the page again, so that it's asked for like any other.
      "--disable-back-forward-cache",
      `--disable-features=${OFF}`,
      ...(headless ? ["--headless=new"] : ["--start-minimized"]),
      ...more,
      "about:blank",
    ];
    const child = spawn(program, args, { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"], windowsHide: false });
    const chrome = new Chrome(child, child.stdio[3] as Writable, child.stdio[4] as Readable);
    try {
      await chrome.keep();
      await chrome.send("Target.setDiscoverTargets", { discover: true }, undefined, START_MS); // tells of tabs that close
      // For the whole browser, so also for workers and whatever else sends: nothing leaves before someone here let it go.
      await chrome.send("Fetch.enable", { patterns: [{ urlPattern: "*", requestStage: "Request" }] });
      await chrome.send("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: true, flatten: true, filter: [{ type: "page" }, { type: "shared_worker" }, { type: "service_worker" }] }); // and of new ones
    } catch (error) {
      chrome.kill();
      throw error;
    }
    return chrome;
  }

  get pid(): number | undefined {
    return this.child.pid;
  }

  /**
   * What a page wanted to send is held as long as the app talks to Chrome. If the app dies, Chrome would let it all go
   * before it ends too. Windows ends what an app started together with it; elsewhere a small process of its own does.
   */
  private async keep(): Promise<void> {
    if (process.platform === "win32") return;
    const [, , , to, from] = this.child.stdio;
    const keeper = spawn("/bin/sh", ["-c", KEEPER, "botdesk-keeper", String(this.child.pid)], { stdio: ["pipe", "pipe", "ignore", to as Writable, from as Readable], detached: true });
    (from as Readable).resume(); // Node stops reading what it hands on
    this.child.once("exit", () => keeper.stdin?.end());
    keeper.stdin?.on("error", () => undefined);
    await new Promise<void>((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("Nothing watches over the browser.")), ANSWER_MS);
      const gone = () => (clearTimeout(timer), reject(new Error("Nothing watches over the browser.")));
      keeper.once("error", gone);
      keeper.once("exit", gone);
      keeper.stdout?.once("data", () => (clearTimeout(timer), resolve()));
    });
    keeper.unref();
  }

  on(listener: (event: CdpEvent) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  onNew(taker: Taker): () => void {
    this.takers.add(taker);
    if (taker.leftOver) for (const tab of this.nobodys.splice(0)) taker.leftOver(tab);
    return () => this.takers.delete(taker);
  }

  /** The tab a session is in; "" for the browser's own. */
  tabOf(session: string): string {
    return this.sessions.get(session) ?? "";
  }

  tabWith(frame: string): string {
    return this.frames.get(frame) ?? this.gone.get(frame) ?? "";
  }

  private leaves(frame: string): void {
    const tab = this.frames.get(frame);
    if (!tab || !this.frames.delete(frame)) return;
    this.gone.set(frame, tab);
    setTimeout(() => this.gone.delete(frame), GONE_MS).unref();
  }

  /** Sends it, just as it is. False when the page doesn't want it any more: then nothing was sent. */
  goes({ id }: Paused): Promise<boolean> {
    if (this.sockets.has(id)) return this.sockets.goes(id);
    return this.send("Fetch.continueRequest", { requestId: id }).then(() => true, () => false);
  }

  fails({ id }: Paused, reason: "Aborted" | "BlockedByClient" = "Aborted"): void {
    if (this.sockets.has(id)) return this.sockets.drops(id);
    void this.send("Fetch.failRequest", { requestId: id, errorReason: reason }).catch(() => undefined);
  }

  /** A new empty tab of the app's own: what Chrome calls it, and the session in it. */
  async opens(): Promise<{ target: string; session: string }> {
    const { targetId } = await this.send("Target.createTarget", { url: this.fresh, background: true });
    const { sessionId } = await this.send("Target.attachToTarget", { targetId, flatten: true });
    return { target: String(targetId), session: String(sessionId) };
  }

  async letGo(session: string): Promise<void> {
    await this.send("Runtime.runIfWaitingForDebugger", {}, session);
  }

  send(method: string, params: Record<string, unknown> = {}, sessionId?: string, timeoutMs = ANSWER_MS): Promise<Record<string, unknown>> {
    if (this.closed) return Promise.reject(new Error("The browser was closed."));
    const id = this.next++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`${method} got no answer.`));
      }, timeoutMs);
      this.pending.set(id, { resolve, reject, timer });
      this.out.write(`${JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) })}\0`);
    });
  }

  /** Closes it the way a person would, so that sign-ins are kept; ends it when it doesn't. */
  async close(): Promise<void> {
    if (this.closed) return;
    const exited = new Promise<void>((resolve) => this.child.once("exit", () => resolve()));
    this.send("Browser.close").catch(() => undefined);
    let timer: NodeJS.Timeout | undefined;
    await Promise.race([exited, new Promise<void>((resolve) => (timer = setTimeout(resolve, CLOSE_MS)))]);
    clearTimeout(timer);
    this.kill();
  }

  private kill(): void {
    if (this.child.exitCode === null) this.child.kill();
    this.end();
  }

  private read(chunk: string): void {
    const messages = (this.left + chunk).split("\0");
    this.left = messages.pop() ?? "";
    for (const text of messages) {
      let message: { id?: number; method?: string; params?: Record<string, unknown>; sessionId?: string; result?: Record<string, unknown>; error?: { message?: string } };
      try {
        message = JSON.parse(text);
      } catch {
        continue;
      }
      const waiting = message.id === undefined ? undefined : this.pending.get(message.id);
      if (waiting) {
        this.pending.delete(message.id!);
        clearTimeout(waiting.timer);
        if (message.error) waiting.reject(new Error(message.error.message ?? "The browser refused."));
        else waiting.resolve(message.result ?? {});
      } else if (message.method) {
        this.follows(message.method, message.params ?? {}, message.sessionId ?? "");
        for (const listener of this.listeners) listener({ method: message.method, params: message.params ?? {}, sessionId: message.sessionId });
      }
    }
  }

  /** What's in which tab, so that everybody's requests are told apart. */
  private follows(method: string, params: Record<string, unknown>, session: string): void {
    const tab = this.sessions.get(session);
    if (method === "Target.attachedToTarget") this.arrived(params as unknown as Attached, tab ?? "");
    else if (method === "Target.detachedFromTarget") this.sessions.delete(String(params.sessionId));
    else if (method === "Page.frameAttached" && tab) this.frames.set(String(params.frameId), tab);
    // Moved into a process of its own, a window is still there.
    else if (method === "Page.frameDetached" && tab && params.reason !== "swap") this.leaves(String(params.frameId));
    else if (method === "Target.targetDestroyed") this.frames.forEach((its, frame) => its === params.targetId && this.leaves(frame));
    else if (method === "Runtime.consoleAPICalled") this.sockets.heard(params, session);
    else if (method === "Debugger.paused") this.sockets.began(session);
    else if (method === "Fetch.requestPaused") void this.paused(params as unknown as Parameters<Chrome["paused"]>[0]);
  }

  private arrived({ sessionId: session, targetInfo: { targetId: target, type, url, openerId }, waitingForDebugger }: Attached, within: string): void {
    if (type === "page" || type === "iframe") {
      const tab = type === "page" ? target : within;
      this.sessions.set(session, tab);
      // A second one for the same. The tab that was there from the start doesn't stand still, and is one of its own.
      if (type === "page" ? this.frames.has(target) : !waitingForDebugger) return;
      this.frames.set(target, tab);
      void this.send("Page.enable", {}, session).catch(() => undefined);
      void this.send("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: true, flatten: true }, session).catch(() => undefined);
      void this.sockets.intoPages(session).catch(() => undefined);
      if (type === "iframe") for (const taker of this.takers) taker.meets(tab, session);
    } else if (type.includes("worker") && !url.startsWith("chrome-extension:")) {
      this.sessions.set(session, within);
      void this.send("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: true, flatten: true }, session).catch(() => undefined); // workers have workers
      if (waitingForDebugger) return void this.sockets.intoWorker(session).catch(() => undefined);
    }
    if (!waitingForDebugger && type !== "page") return;
    const tab: NewTab = { target, session, opener: openerId ?? "" };
    if (type === "page" && [...this.takers].some((taker) => taker.takesTab(tab))) return;
    if (type === "page" && url !== this.fresh) {
      const who = [...this.takers].filter((taker) => taker.leftOver);
      if (who.length === 0) this.nobodys.push(tab);
      for (const taker of who) taker.leftOver!(tab);
    }
    void this.letGo(session).catch(() => undefined);
  }

  private async paused({ requestId: id, frameId: frame, request, resourceType: type, redirectedRequestId: before = "", networkId: network = "" }: { requestId: string; frameId: string; request: PageRequest; resourceType: string; redirectedRequestId?: string; networkId?: string }): Promise<void> {
    const isPage = type === "Document";
    // The word that there's a new window in a page can come after what it wants. A worker's own never comes.
    for (let look = 0; look < 10 && !this.tabWith(frame) && (isPage || request.method !== "GET"); look++) await new Promise((resolve) => setTimeout(resolve, 20));
    this.offers({ id, request, tab: this.tabWith(frame), frame, isPage, type, before, network });
  }

  /** To the one it's most of. What isn't of the web stays in the browser, and what's nobody's is the person's own. */
  private offers(paused: Paused): void {
    const { request } = paused;
    const claims = /^(?:https?|wss?):/.test(request.url) ? [...this.takers].map((taker) => ({ taker, much: taker.claims(paused) })).filter(({ much }) => much > 0) : [];
    if (claims.length === 0) return void this.goes(paused);
    claims.reduce((most, each) => (each.much > most.much ? each : most)).taker.takesRequest(paused);
  }

  private end(): void {
    if (this.closed) return;
    this.closed = true;
    for (const { reject, timer } of this.pending.values()) {
      clearTimeout(timer);
      reject(new Error("The browser was closed."));
    }
    this.pending.clear();
    for (const listener of this.listeners) listener({ method: "closed", params: {} });
  }
}
