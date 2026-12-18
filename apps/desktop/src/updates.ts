/*
 * New versions of the app, as the person sees them: what electron-updater says (checking, a new
 * version, downloading, ready to install, an error) folded into one UpdateState the page and the
 * menu can show. No Electron here: auto-update.ts feeds the events and does the installing.
 */

export type UpdateStatus = "idle" | "checking" | "up-to-date" | "available" | "downloading" | "ready" | "error" | "unsupported";

export interface UpdateState {
  currentVersion: string;
  /** "unsupported": not the installed app (developing), so it can't update itself. */
  status: UpdateStatus;
  /** The new version, once there is one. */
  version: string | null;
  /** Plain text, at most 4000 characters. */
  releaseNotes: string | null;
  /** The new version's GitHub release page. */
  releaseUrl: string | null;
  /** 0–100 while downloading. */
  percent: number | null;
  /** When the last check ended (ISO). */
  checkedAt: string | null;
  /** A short sentence for people. */
  error: string | null;
}

/** What electron-updater says about a version (only what's read here). */
export interface UpdateInfoLike {
  version?: unknown;
  releaseNotes?: string | readonly { version: string; note: string | null }[] | null;
}

/** electron-updater's events, by their names. */
export type UpdateEvent =
  | { type: "checking-for-update" }
  | { type: "update-available"; info: UpdateInfoLike }
  | { type: "update-not-available"; info?: UpdateInfoLike }
  | { type: "download-progress"; percent: number }
  | { type: "update-downloaded"; info: UpdateInfoLike }
  | { type: "error"; message: string };

/** Where new versions are published: electron-builder.config.cjs's `publish` (a test keeps them equal). */
export const RELEASES = { owner: "alihassan-coder", repo: "botdesk", tagNamePrefix: "desktop-v" } as const;

const MAX_NOTES = 4000;
const VERSION = /^\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,40})?$/;

export function initialUpdateState(currentVersion: string, supported: boolean): UpdateState {
  return {
    currentVersion,
    status: supported ? "idle" : "unsupported",
    version: null,
    releaseNotes: null,
    releaseUrl: null,
    percent: null,
    checkedAt: null,
    error: null,
  };
}

/**
 * The state after one event. A downloaded update stays ready whatever later checks say (it
 * installs on the next quit), and a check during a download doesn't interrupt it.
 */
export function nextUpdateState(state: UpdateState, event: UpdateEvent, now: Date): UpdateState {
  if (state.status === "unsupported") return state;
  const busy = state.status === "downloading" || state.status === "ready";
  switch (event.type) {
    case "checking-for-update":
      return busy ? state : { ...state, status: "checking", error: null };
    case "update-not-available":
      if (busy) return state;
      return { ...state, status: "up-to-date", version: null, releaseNotes: null, releaseUrl: null, percent: null, error: null, checkedAt: now.toISOString() };
    case "update-available":
      if (busy) return { ...state, checkedAt: now.toISOString() };
      return { ...state, ...aboutVersion(event.info), status: "available", percent: null, error: null, checkedAt: now.toISOString() };
    case "download-progress":
      if (state.status === "ready") return state;
      return { ...state, status: "downloading", percent: percentOf(event.percent), error: null };
    case "update-downloaded":
      return { ...state, ...aboutVersion(event.info), status: "ready", percent: null, error: null };
    case "error": {
      if (state.status === "ready") return state;
      const during = state.status === "downloading" ? "download" : "check";
      const error = describeUpdateError(event.message, during);
      return { ...state, status: "error", percent: null, error, ...(during === "check" ? { checkedAt: now.toISOString() } : {}) };
    }
  }
}

/** A short sentence for an updater error; never the raw message (it can hold paths and URLs). */
export function describeUpdateError(message: string, during: "check" | "download"): string {
  if (/not signed|signature|checksum mismatch|sha512/i.test(message)) return "The update couldn't be verified, so it wasn't installed.";
  if (during === "download") return "The update couldn't be downloaded. BotDesk will try again later.";
  if (/\b404\b|cannot find latest|no published versions|unable to find latest version/i.test(message)) return "No update has been published for this app yet.";
  if (/net::ERR_|ENOTFOUND|EAI_AGAIN|ECONNREFUSED|ECONNRESET|ETIMEDOUT|getaddrinfo|socket hang up|network/i.test(message)) {
    return "Couldn't reach the update server. Check the internet connection.";
  }
  return "Couldn't check for updates.";
}

/** Release notes as plain text: GitHub gives HTML, or a list of notes per version. */
export function releaseNotesText(notes: UpdateInfoLike["releaseNotes"] | undefined): string | null {
  if (notes == null) return null;
  const text =
    typeof notes === "string"
      ? htmlToText(notes)
      : notes
          .flatMap((entry) => {
            const body = entry.note ? htmlToText(entry.note) : "";
            return body ? [`${String(entry.version).slice(0, 40)}\n${body}`] : [];
          })
          .join("\n\n");
  if (!text) return null;
  return text.length > MAX_NOTES ? `${text.slice(0, MAX_NOTES - 1)}…` : text;
}

/** What the menu's "Check for updates…" says afterwards; `restart` offers Restart now. */
export function menuCheckMessage(state: UpdateState): { message: string; detail: string; restart: boolean } {
  const notes = state.releaseNotes ? `${cut(state.releaseNotes, 1500)}\n\n` : "";
  switch (state.status) {
    case "up-to-date":
      return { message: "BotDesk is up to date.", detail: `Version ${state.currentVersion} is the newest version.`, restart: false };
    case "available":
    case "downloading": {
      const percent = state.percent === null ? "" : ` (${state.percent}%)`;
      return { message: `BotDesk ${state.version ?? "update"} is downloading${percent}.`, detail: `${notes}BotDesk will say when it's ready to install.`, restart: false };
    }
    case "ready":
      return { message: `BotDesk ${state.version ?? "update"} is ready to install.`, detail: `${notes}Restart BotDesk to finish updating.`, restart: true };
    case "error":
      return { message: state.error ?? "Couldn't check for updates.", detail: "BotDesk checks again every few hours.", restart: false };
    case "unsupported":
      return { message: "Updates work in the installed app only.", detail: "This copy runs from the source code. Start it with BOTDESK_FAKE_UPDATE=1 to see how an update looks.", restart: false };
    case "idle":
    case "checking":
      return { message: "Checking for updates…", detail: "", restart: false };
  }
}

/** Does the updating: electron-updater in the installed app, FakeUpdater while developing. */
export interface Updater {
  check(): Promise<unknown>;
  install(): void | Promise<void>;
}

export interface UpdatesOptions {
  currentVersion: string;
  /** False while developing: nothing is checked, the status stays "unsupported". */
  supported: boolean;
  updater: Updater;
  now?: () => Date;
}

/** The update state and its changes; auto-update.ts feeds it the updater's events. */
export class Updates {
  private current: UpdateState;
  private readonly listeners = new Set<(state: UpdateState) => void>();
  private readonly now: () => Date;

  constructor(private readonly options: UpdatesOptions) {
    this.current = initialUpdateState(options.currentVersion, options.supported);
    this.now = options.now ?? (() => new Date());
  }

  state(): UpdateState {
    return this.current;
  }

  onChange(listener: (state: UpdateState) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  handle(event: UpdateEvent): void {
    const next = nextUpdateState(this.current, event, this.now());
    if (sameState(next, this.current)) return;
    this.current = next;
    for (const listener of this.listeners) listener(next);
  }

  /** Checks now; resolves once the check has an answer (a download goes on after). */
  async check(): Promise<UpdateState> {
    if (this.current.status === "unsupported") return this.current;
    try {
      await this.options.updater.check();
    } catch (error) {
      this.handle({ type: "error", message: error instanceof Error ? error.message : String(error) });
    }
    return this.current;
  }

  /** Restarts into the downloaded version; does nothing until one is ready. */
  async install(): Promise<void> {
    if (this.current.status !== "ready") return;
    await this.options.updater.install();
  }
}

/** Installing in the installed app, step by step, so a failure can be undone. */
export interface InstallSteps {
  /** Gets the app ready to quit for the installer: ends local turns, stops hiding to the tray. */
  prepare(): Promise<void>;
  /** Starts the installer; the app should begin to quit right after. */
  start(): void;
  /** True once the app begins to quit; false if it hasn't within `waitMs`. */
  quitBegins(waitMs: number): Promise<boolean>;
  /** Puts back what `prepare` changed, so the app works on. */
  undo(): void;
}

/** How long the installer gets to take over before the install counts as failed. */
export const INSTALL_TAKEOVER_MS = 10_000;

/** Installs, or puts the app back the way it was and says why (the downloaded update still installs on the next quit). */
export async function installOrUndo(steps: InstallSteps, waitMs = INSTALL_TAKEOVER_MS): Promise<void> {
  await steps.prepare();
  const begins = steps.quitBegins(waitMs); // listening before starting: the quit can begin at once
  let started = true;
  try {
    steps.start();
  } catch (error) {
    started = false;
    console.warn("[botdesk] The update couldn't start installing:", error instanceof Error ? error.message : error);
  }
  if ((await begins) && started) return;
  steps.undo();
  throw new Error("The update couldn't be installed now. BotDesk will try again the next time it quits.");
}

export interface FakeTiming {
  stepMs: number;
  steps: number;
}

/**
 * BOTDESK_FAKE_UPDATE=1 while developing: a pretend newer version that "downloads" over about six
 * seconds and is then ready, through the same events as the real updater. Installing only logs.
 */
export class FakeUpdater implements Updater {
  private running = false;

  constructor(
    private readonly currentVersion: string,
    private readonly emit: (event: UpdateEvent) => void,
    private readonly timing: FakeTiming = { stepMs: 500, steps: 12 },
    private readonly log: (message: string) => void = console.info,
  ) {}

  async check(): Promise<void> {
    if (this.running) return;
    this.running = true;
    const version = nextPatch(this.currentVersion);
    const info: UpdateInfoLike = {
      version,
      releaseNotes: `<h2>BotDesk ${version}</h2><p>This is a pretend update, shown because BOTDESK_FAKE_UPDATE=1.</p><ul><li>See how a new version is announced</li><li>Watch it download</li><li>Restart to install (nothing is installed)</li></ul>`,
    };
    this.emit({ type: "checking-for-update" });
    await wait(this.timing.stepMs);
    this.emit({ type: "update-available", info });
    void this.download(info);
  }

  install(): void {
    this.log("[botdesk] Fake update: the installed app would restart into the new version now.");
  }

  private async download(info: UpdateInfoLike): Promise<void> {
    for (let step = 1; step <= this.timing.steps; step++) {
      await wait(this.timing.stepMs);
      this.emit({ type: "download-progress", percent: (step / this.timing.steps) * 100 });
    }
    this.emit({ type: "update-downloaded", info });
    this.running = false;
  }
}

/* ---------- inside ---------- */

function aboutVersion(info: UpdateInfoLike): Pick<UpdateState, "version" | "releaseNotes" | "releaseUrl"> {
  const version = typeof info.version === "string" && VERSION.test(info.version) ? info.version : null;
  return {
    version,
    releaseNotes: releaseNotesText(info.releaseNotes),
    releaseUrl: version ? `https://github.com/${RELEASES.owner}/${RELEASES.repo}/releases/tag/${RELEASES.tagNamePrefix}${version}` : null,
  };
}

function percentOf(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.floor(Math.min(100, Math.max(0, value)));
}

const ENTITIES: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };

/** HTML to plain text: block ends become line breaks, list items get a bullet, tags and scripts go. */
function htmlToText(html: string): string {
  const text = html
    .replace(/<(script|style)\b[\s\S]*?<\/\1\s*>/gi, "")
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<li\b[^>]*>/gi, "• ")
    .replace(/<\/li\s*>/gi, "\n")
    .replace(/<\/(p|div|h[1-6]|ul|ol|blockquote|pre|table|tr)\s*>/gi, "\n\n")
    .replace(/<[^>]*>/g, "")
    .replace(/&(#\d{1,7}|#x[0-9a-f]{1,6}|[a-z]+);/gi, (entity, name: string) => {
      if (name[0] !== "#") return ENTITIES[name.toLowerCase()] ?? entity;
      const code = name[1] === "x" || name[1] === "X" ? parseInt(name.slice(2), 16) : parseInt(name.slice(1), 10);
      return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : "";
    });
  return text
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .map((line) => line.replace(/[ \t\u00a0]+/g, " ").trim())
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function nextPatch(version: string): string {
  const match = /^(\d+)\.(\d+)\.(\d+)/.exec(version);
  return match ? `${match[1]}.${match[2]}.${Number(match[3]) + 1}` : "0.0.1";
}

function cut(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

function sameState(a: UpdateState, b: UpdateState): boolean {
  return (Object.keys(a) as (keyof UpdateState)[]).every((key) => a[key] === b[key]);
}

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
