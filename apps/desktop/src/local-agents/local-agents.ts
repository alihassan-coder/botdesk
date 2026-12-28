/*
 * LocalAgents: the one module the app's main process and the bridge use (contract, "Desktop app").
 * It holds this computer's link, the last check of its tools, the working folder and the runner,
 * and tells the page what changed. No Electron here: index.ts passes in the native pieces.
 */
import { mkdir } from "node:fs/promises";
import type { AgentAdapter, AgentEnv } from "./agents/adapter";
import { parseLinkInput } from "./checks";
import { detectAgents, settleChecks } from "./detection";
import type { LinkKeeper } from "./link-store";
import type { Browsers } from "./browser/browsers";
import { Runner, type RunnerTiming } from "./runner";
import { createDesktopApi, DesktopApiError, NetworkError, type Fetch } from "./server-api";
import type { FolderSettings } from "./settings-store";
import type { AgentId, Connection, DetectedAgent, Link, LocalAgentsState } from "./types";

export interface LocalAgentsOptions {
  platform: LocalAgentsState["platform"];
  appVersion: string;
  computerName: string;
  env: AgentEnv & { stopAll(): Promise<void> };
  adapters: Map<AgentId, AgentAdapter>;
  links: LinkKeeper;
  folders: FolderSettings;
  /** The bots' own browsers (ADR 0058); absent where they have none. */
  browsers?: Pick<Browsers, "available" | "call" | "closeAll" | "kept" | "forget" | "belongTo" | "asksOn" | "stopsAsking">;
  fetch: Fetch;
  /** The native folder picker; null when cancelled. */
  pickFolder(current: string): Promise<string | null>;
  openPath(path: string): Promise<void>;
  /** Keeps the computer from going to sleep by itself, or lets it again. */
  keepAwake(on: boolean): void;
  /** Every 10 minutes while linked. */
  detectEveryMs?: number;
  runnerTiming?: Partial<RunnerTiming>;
}

/** A link the page asked for that didn't work; `message` is for people. */
export class LinkError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "LinkError";
  }
}

const DETECT_EVERY_MS = 10 * 60 * 1000;

export class LocalAgents {
  private link: Link | null = null;
  private runner: Runner | null = null;
  private agents: DetectedAgent[] = [];
  /** Ready agents whose last re-check failed, kept ready this once. */
  private excused = new Set<AgentId>();
  private detected = false;
  private detecting: Promise<DetectedAgent[]> | null = null;
  /** The server refused the token: the link was forgotten. */
  private refused = false;
  private detectTimer: NodeJS.Timeout | null = null;
  /** The computer is kept awake, for a turn. */
  private awake = false;
  private readonly listeners = new Set<(state: LocalAgentsState) => void>();

  constructor(private readonly options: LocalAgentsOptions) {}

  /** Picks up a saved link: checks the tools, then starts taking turns. */
  async start(): Promise<void> {
    const saved = await this.options.links.load();
    if (this.link) return; // linked from the page meanwhile
    this.link = saved;
    if (!saved) await this.options.browsers?.belongTo(null); // what couldn't be cleared when it was unlinked
    this.changed();
    if (this.link) this.whileLinked();
  }

  state(): LocalAgentsState {
    const { links, folders } = this.options;
    return {
      computerName: this.options.computerName,
      platform: this.options.platform,
      appVersion: this.options.appVersion,
      linked: this.link !== null,
      desktopId: this.link?.desktopId ?? null,
      connection: this.connection(),
      folder: folders.folder,
      detecting: this.detecting !== null,
      agents: this.agents,
      activeTurns: this.runner?.activeTurns() ?? [],
      secureStorage: links.secure,
      browserKept: this.options.browsers?.kept() ?? false,
      asksOn: this.options.browsers?.asksOn() ?? [],
    };
  }

  /** The state, after starting a first check of the tools if there hasn't been one. */
  stateForPage(): LocalAgentsState {
    if (!this.detected && !this.detecting) void this.detect();
    return this.state();
  }

  onChange(listener: (state: LocalAgentsState) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  /** Checks every tool again (one check at a time); reports them when linked. */
  async detect(): Promise<LocalAgentsState> {
    if (!this.detecting) {
      this.detecting = detectAgents(this.options.adapters, this.options.env).finally(() => {
        this.detecting = null;
      });
      this.changed();
      const settled = settleChecks(this.agents, await this.detecting, this.excused);
      this.agents = settled.agents;
      this.excused = settled.excused;
      this.detected = true;
      this.runner?.report(this.agents);
      this.changed();
    } else {
      await this.detecting;
    }
    return this.state();
  }

  /** Links this computer: checks the address and the token with the server first. Throws LinkError. */
  async linkTo(input: unknown, serverOrigin: string): Promise<LocalAgentsState> {
    const parsed = parseLinkInput(input, serverOrigin);
    if (!parsed.ok) throw new LinkError(parsed.error);
    try {
      await createDesktopApi({ link: parsed.link, fetch: this.options.fetch }).getDesktop();
    } catch (error) {
      if (error instanceof DesktopApiError && (error.status === 401 || error.status === 404)) throw new LinkError("The server didn't accept this link. Try linking again.");
      if (error instanceof NetworkError) throw new LinkError("Couldn't reach the BotDesk server to check the link.");
      throw new LinkError(error instanceof Error ? error.message : "Couldn't check the link.");
    }
    await this.stopRunner("unlinked");
    // Whoever links this computer next doesn't find the last person's sign-ins: a linked computer is one person's.
    await this.options.browsers?.belongTo(parsed.link.desktopId);
    await this.options.links.save(parsed.link);
    this.link = parsed.link;
    this.refused = false;
    this.whileLinked();
    this.changed();
    return this.state();
  }

  /** Forgets the link on this computer; the page deletes the desktop on the server. */
  async unlink(): Promise<LocalAgentsState> {
    await this.forget(false);
    return this.state();
  }

  async chooseFolder(): Promise<LocalAgentsState> {
    const picked = await this.options.pickFolder(this.options.folders.folder);
    if (picked) {
      this.options.folders.setFolder(picked);
      this.changed();
    }
    return this.state();
  }

  /** Closes the bots' browsers and forgets the sites they're signed in to. Throws LinkError. */
  async forgetSites(): Promise<LocalAgentsState> {
    try {
      await this.options.browsers?.forget();
    } catch {
      throw new LinkError("Something still uses the bots' browser. Close its windows and try again.");
    } finally {
      this.changed();
    }
    return this.state();
  }

  /** On this site the bots' browsers ask no more about what was refused there. */
  stopAsking(site: unknown): LocalAgentsState {
    if (typeof site === "string") this.options.browsers?.stopsAsking(site);
    this.changed();
    return this.state();
  }

  async openFolder(): Promise<void> {
    const folder = this.options.folders.folder;
    await mkdir(folder, { recursive: true });
    await this.options.openPath(folder);
  }

  /** Something runs that quitting would cut off: a turn, or a tool being checked. */
  busy(): boolean {
    return (this.runner?.activeTurns().length ?? 0) > 0 || this.detecting !== null;
  }

  /** The computer woke from sleep: turns that were cut off carry on. */
  woke(): void {
    this.runner?.woke();
  }

  /** After a stop() that didn't end in quitting (an update that couldn't install): takes turns again. */
  resume(): void {
    if (this.link && !this.runner) this.whileLinked();
  }

  /** Quitting: every agent and child process ends. Turns go on once the app is open again, where the server can do that. */
  async stop(): Promise<void> {
    this.clearDetectTimer();
    await this.stopRunner("quit");
    await this.options.env.stopAll();
  }

  /* ---------- inside ---------- */

  private connection(): Connection {
    if (!this.link) return this.refused ? "unlinked" : "off";
    return this.runner?.connection ?? "connecting";
  }

  private changed(): void {
    const working = (this.runner?.atWork() ?? 0) > 0;
    if (working !== this.awake) {
      this.awake = working;
      this.options.keepAwake(working);
    }
    const state = this.state();
    for (const listener of this.listeners) listener(state);
  }

  /** Checks the tools (unless done already), then starts the runner; checks again every 10 minutes. */
  private whileLinked(): void {
    const link = this.link;
    if (!link) return;
    this.clearDetectTimer();
    this.detectTimer = setInterval(() => void this.detect(), this.options.detectEveryMs ?? DETECT_EVERY_MS);
    this.detectTimer.unref?.();
    const ready = this.detected ? Promise.resolve() : this.detect().then(() => undefined);
    void ready.then(async () => {
      await this.options.browsers?.belongTo(link.desktopId);
      if (this.link !== link || this.runner) return;
      this.runner = new Runner({
        api: createDesktopApi({ link, fetch: this.options.fetch }),
        token: link.token,
        adapters: this.options.adapters,
        env: this.options.env,
        appVersion: this.options.appVersion,
        agents: () => this.agents,
        folderFor: (handle) => this.options.folders.botFolder(handle),
        browsers: this.options.browsers,
        onChange: () => this.changed(),
        onUnauthorized: () => void this.forget(true),
        timing: this.options.runnerTiming,
      });
      this.runner.start();
      this.changed();
    });
  }

  private async forget(refused: boolean): Promise<void> {
    this.clearDetectTimer();
    this.link = null;
    this.refused = refused;
    this.options.links.clear();
    await this.stopRunner("unlinked");
    await this.options.browsers?.belongTo(null);
    this.changed();
  }

  private async stopRunner(reason: "quit" | "unlinked"): Promise<void> {
    const runner = this.runner;
    this.runner = null;
    await runner?.stop(reason);
    await this.options.browsers?.closeAll();
    this.changed();
  }

  private clearDetectTimer(): void {
    if (this.detectTimer) clearInterval(this.detectTimer);
    this.detectTimer = null;
  }
}
