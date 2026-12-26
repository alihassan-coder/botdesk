/*
 * The Chrome, Edge or other Chromium browser that's on this computer, started for the bots with a profile of its own
 * (ADR 0058): the person's own windows, history and sign-ins aren't in it. Spoken to over a pipe that only this
 * process holds, never a port: with a port any program here could use the sites the person signed in to.
 */
import { spawn, type ChildProcess } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir } from "node:fs/promises";
import { delimiter, join } from "node:path";
import type { Readable, Writable } from "node:stream";

export type CdpEvent = { method: string; params: Record<string, unknown>; sessionId?: string };

/** A tab that was just opened. It stands still until it's let go, so that whoever takes it is there before its first page. */
export interface NewTab {
  target: string;
  session: string;
  /** The tab whose page opened it, also when that cut the tie (`noopener`); "" for one the person opened. */
  opener: string;
}

const ANSWER_MS = 20_000;
const START_MS = 30_000;
const CLOSE_MS = 5_000;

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
  targetInfo: { targetId: string; openerId?: string };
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

export class Chrome {
  private readonly pending = new Map<number, { resolve(result: Record<string, unknown>): void; reject(error: Error): void; timer: NodeJS.Timeout }>();
  private readonly listeners = new Set<(event: CdpEvent) => void>();
  private readonly takers = new Set<(tab: NewTab) => boolean>();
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
    await mkdir(profile, { recursive: true });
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
      ...(headless ? ["--headless=new"] : ["--start-minimized"]),
      ...more,
      "about:blank",
    ];
    const child = spawn(program, args, { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"], windowsHide: false });
    const chrome = new Chrome(child, child.stdio[3] as Writable, child.stdio[4] as Readable);
    try {
      await chrome.keep();
      await chrome.send("Target.setDiscoverTargets", { discover: true }, undefined, START_MS); // tells of tabs that close
      await chrome.send("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: true, flatten: true, filter: [{ type: "page" }] }); // and of new ones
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

  /** `take` answers whether it takes a new tab, and then lets it go itself (`letGo`). One nobody takes is the person's own. */
  onNewTab(take: (tab: NewTab) => boolean): () => void {
    this.takers.add(take);
    return () => this.takers.delete(take);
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
        if (message.method === "Target.attachedToTarget") this.arrived(message.params as unknown as Attached);
        for (const listener of this.listeners) listener({ method: message.method, params: message.params ?? {}, sessionId: message.sessionId });
      }
    }
  }

  private arrived({ sessionId: session, targetInfo, waitingForDebugger }: Attached): void {
    if (!waitingForDebugger) return;
    const tab = { target: targetInfo.targetId, session, opener: targetInfo.openerId ?? "" };
    if (![...this.takers].some((take) => take(tab))) void this.letGo(session).catch(() => undefined);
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
