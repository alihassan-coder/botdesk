/*
 * The desktop app (apps/desktop, ADR 0031) opens this web app in its window and adds a small
 * bridge, `window.botdesk`. This is the only module that touches it. In a normal browser there is
 * no bridge and every function here does nothing.
 *
 * Newer apps add two parts (ADR 0033): `localAgents` (link this computer, its AI tools) and
 * `updates` (the app's own update). Apps from before them (0.1.0) have neither, so each is
 * checked on its own. What they send is read field by field into the web app's own types, so a
 * small change in the app's shapes is fixed here, in one place.
 */
import type { AppUpdate, AppUpdateStatus, DesktopPlatform, LocalAgent, LocalAgentId, LocalAgentStatus, LocalAgentsState } from "@/data/types";

/** What the desktop app shows for the page: a notification that opens `path` when clicked. */
export interface DesktopNotice {
  title: string;
  body: string;
  /** A page of this app, like "/approvals". */
  path: string;
}

/** What linking this computer hands the app: the desktop's token goes to the app, never back. */
export interface LinkInput {
  desktopId: string;
  token: string;
  /** The API's origin, which the app checks against the window's server. */
  apiOrigin: string;
}

interface LocalAgentsBridge {
  getState(): Promise<unknown>;
  detect(): Promise<unknown>;
  link(input: LinkInput): Promise<unknown>;
  unlink(): Promise<unknown>;
  chooseFolder(): Promise<unknown>;
  openFolder(): Promise<void>;
  /** Since 0.5.0; from then on the state can say `browserKept`. */
  forgetSites?(): Promise<unknown>;
  /** Since 0.5.1; from then on the state can say `asksOn`. */
  stopAsking?(site: string): Promise<unknown>;
  onChange(listener: (state: unknown) => void): () => void;
}

interface UpdatesBridge {
  getState(): Promise<unknown>;
  check(): Promise<unknown>;
  install(): Promise<void>;
  onChange(listener: (state: unknown) => void): () => void;
}

interface DesktopBridge {
  isDesktop: true;
  version: string;
  notify(notice: DesktopNotice): void;
  setWaitingCount(count: number): void;
  localAgents?: unknown;
  updates?: unknown;
}

/** The desktop app's own limits (apps/desktop/src/rules.ts): longer text is refused there, so it's cut here. */
const TITLE_MAX = 120;
const BODY_MAX = 400;
const COUNT_MAX = 999;

function bridge(): DesktopBridge | null {
  if (typeof window === "undefined") return null;
  const candidate = (window as { botdesk?: Partial<DesktopBridge> }).botdesk;
  return candidate?.isDesktop === true && typeof candidate.notify === "function" && typeof candidate.setWaitingCount === "function"
    ? (candidate as DesktopBridge)
    : null;
}

/** True inside the BotDesk desktop app. */
export function isDesktop(): boolean {
  return bridge() !== null;
}

/** The desktop app's version ("0.2.0"); null in a browser. */
export function desktopAppVersion(): string | null {
  const version = bridge()?.version;
  return typeof version === "string" ? version : null;
}

/** A system notification from the desktop app. Nothing in a browser. */
export function notifyOnDesktop(notice: DesktopNotice): void {
  bridge()?.notify({ title: cut(notice.title, TITLE_MAX), body: cut(notice.body, BODY_MAX), path: notice.path });
}

/** How many approvals wait, on the taskbar or Dock icon and the tray. Nothing in a browser. */
export function setDesktopWaitingCount(count: number): void {
  bridge()?.setWaitingCount(Math.min(COUNT_MAX, Math.max(0, Math.floor(count) || 0)));
}

function cut(text: string, max: number): string {
  return text.length <= max ? text : `${text.slice(0, max - 1).trimEnd()}…`;
}

/* ---------- Local agents and updates (ADR 0033) ---------- */

const LOCAL_AGENT_METHODS = ["getState", "detect", "link", "unlink", "chooseFolder", "openFolder", "onChange"] as const;
const UPDATE_METHODS = ["getState", "check", "install", "onChange"] as const;

/** One part of the bridge, if it has every method (an older or odd app may have some). */
function part<T>(value: unknown, methods: readonly string[]): T | null {
  if (typeof value !== "object" || value === null) return null;
  return methods.every((m) => typeof (value as Record<string, unknown>)[m] === "function") ? (value as T) : null;
}

const localAgentsBridge = () => part<LocalAgentsBridge>(bridge()?.localAgents, LOCAL_AGENT_METHODS);
const updatesBridge = () => part<UpdatesBridge>(bridge()?.updates, UPDATE_METHODS);

/**
 * This computer's local agents, through the desktop app. In a browser, or in an app too old to
 * have them, `available()` is false, reads give null and the rest does nothing. Errors from the
 * app (say, it refused a link) come back as plain sentences.
 */
export const localAgents = {
  available: (): boolean => localAgentsBridge() !== null,
  getState: () => callForState((b) => b.getState()),
  /** Check the tools again. */
  detect: () => callForState((b) => b.detect()),
  link: (input: LinkInput) => callForState((b) => b.link(input)),
  /** Forget the link on this computer (the web deletes the desktop on the server). */
  unlink: () => callForState((b) => b.unlink()),
  /** The native folder picker; cancelling leaves the folder as it was. */
  chooseFolder: () => callForState((b) => b.chooseFolder()),
  async openFolder(): Promise<void> {
    const b = localAgentsBridge();
    if (b) await b.openFolder().catch(rethrowPlain);
  },
  /** Sign the bots' own browser out of every site. */
  forgetSites: () => callForState((b) => b.forgetSites?.() ?? b.getState()),
  /** What was refused on this site in the bots' own browser counts no more. */
  stopAsking: (site: string) => callForState((b) => b.stopAsking?.(site) ?? b.getState()),
  onChange(listener: (state: LocalAgentsState) => void): () => void {
    const b = localAgentsBridge();
    if (!b) return () => {};
    const stop = b.onChange((raw) => listener(toLocalAgentsState(raw)));
    return typeof stop === "function" ? stop : () => {};
  },
};

async function callForState(call: (b: LocalAgentsBridge) => Promise<unknown>): Promise<LocalAgentsState | null> {
  const b = localAgentsBridge();
  if (!b) return null;
  return toLocalAgentsState(await call(b).catch(rethrowPlain));
}

/** The desktop app's own updates. Like `localAgents`, safe to call anywhere. */
export const appUpdates = {
  available: (): boolean => updatesBridge() !== null,
  getState: () => callForUpdate((b) => b.getState()),
  check: () => callForUpdate((b) => b.check()),
  /** Quit, install the downloaded version and open again. */
  async install(): Promise<void> {
    const b = updatesBridge();
    if (b) await b.install().catch(rethrowPlain);
  },
  onChange(listener: (update: AppUpdate) => void): () => void {
    const b = updatesBridge();
    if (!b) return () => {};
    const stop = b.onChange((raw) => listener(toAppUpdate(raw)));
    return typeof stop === "function" ? stop : () => {};
  },
};

async function callForUpdate(call: (b: UpdatesBridge) => Promise<unknown>): Promise<AppUpdate | null> {
  const b = updatesBridge();
  if (!b) return null;
  return toAppUpdate(await call(b).catch(rethrowPlain));
}

/**
 * Electron wraps an error thrown in the app as "Error invoking remote method 'x': Error: <message>".
 * Only the message is for people.
 */
function rethrowPlain(error: unknown): never {
  const message = error instanceof Error ? error.message : String(error);
  const plain = message.replace(/^Error invoking remote method '[^']*': /, "").replace(/^(\w*Error: )+/, "");
  throw new Error(plain || "The desktop app couldn't do that.");
}

/* ---------- Reading what the app sends ---------- */

type Raw = Record<string, unknown>;

const AGENT_IDS: readonly LocalAgentId[] = ["claude-code", "codex", "opencode", "antigravity", "copilot"];
const AGENT_STATUSES: readonly LocalAgentStatus[] = ["ready", "signed_out", "not_installed", "error"];
const PLATFORMS: readonly DesktopPlatform[] = ["win32", "darwin", "linux"];
const CONNECTIONS: readonly LocalAgentsState["connection"][] = ["off", "connecting", "online", "offline", "unlinked"];
const UPDATE_STATUSES: readonly AppUpdateStatus[] = ["idle", "checking", "up-to-date", "available", "downloading", "ready", "error", "unsupported"];

const asRaw = (value: unknown): Raw => (typeof value === "object" && value !== null ? (value as Raw) : {});
const text = (value: unknown, fallback = ""): string => (typeof value === "string" ? value : fallback);
const textOrNull = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);
const oneOf = <T extends string>(value: unknown, options: readonly T[], fallback: T): T =>
  options.includes(value as T) ? (value as T) : fallback;

/**
 * A local agent as the app (or the API, which keeps the app's report) describes it. Tools this
 * web app doesn't know give null and are dropped, as the API drops them.
 */
export function toLocalAgent(value: unknown): LocalAgent | null {
  const raw = asRaw(value);
  if (!AGENT_IDS.includes(raw.id as LocalAgentId)) return null;
  const models = Array.isArray(raw.models) ? raw.models.map(asRaw).filter((m) => typeof m.id === "string") : [];
  return {
    id: raw.id as LocalAgentId,
    name: text(raw.name, raw.id as string),
    version: textOrNull(raw.version),
    status: oneOf(raw.status, AGENT_STATUSES, "error"),
    detail: textOrNull(raw.detail),
    signInCommand: textOrNull(raw.signInCommand),
    usesApiKey: raw.usesApiKey === true,
    models: models.map((m) => ({ id: m.id as string, name: text(m.name, m.id as string) })),
  };
}

export function toLocalAgentsState(value: unknown): LocalAgentsState {
  const raw = asRaw(value);
  const agents = Array.isArray(raw.agents) ? raw.agents.map(toLocalAgent).filter((a) => a !== null) : [];
  const turns = Array.isArray(raw.activeTurns) ? raw.activeTurns.map(asRaw).filter((t) => typeof t.id === "string") : [];
  const desktopId = textOrNull(raw.desktopId);
  return {
    computerName: text(raw.computerName, "This computer"),
    platform: oneOf(raw.platform, PLATFORMS, "win32"),
    appVersion: text(raw.appVersion),
    linked: raw.linked === true && desktopId !== null,
    desktopId,
    connection: oneOf(raw.connection, CONNECTIONS, "off"),
    folder: text(raw.folder),
    detecting: raw.detecting === true,
    agents,
    activeTurns: turns.map((t) => ({ id: t.id as string, botName: text(t.botName), agent: text(t.agent), startedAt: text(t.startedAt) })),
    // Only an explicit false says the link won't outlive the app.
    secureStorage: raw.secureStorage !== false,
    browserKept: raw.browserKept === true,
    asksOn: Array.isArray(raw.asksOn) ? raw.asksOn.filter((site): site is string => typeof site === "string") : [],
  };
}

/** A link the page may open: https only (the release page), never javascript:, file: or plain http. */
function httpsOrNull(value: unknown): string | null {
  if (typeof value !== "string") return null;
  try {
    return new URL(value).protocol === "https:" ? value : null;
  } catch {
    return null;
  }
}

export function toAppUpdate(value: unknown): AppUpdate {
  const raw = asRaw(value);
  const percent = typeof raw.percent === "number" && Number.isFinite(raw.percent) ? Math.round(Math.min(100, Math.max(0, raw.percent))) : null;
  return {
    currentVersion: text(raw.currentVersion),
    status: oneOf(raw.status, UPDATE_STATUSES, "idle"),
    version: textOrNull(raw.version),
    releaseNotes: textOrNull(raw.releaseNotes),
    releaseUrl: httpsOrNull(raw.releaseUrl),
    percent,
    checkedAt: textOrNull(raw.checkedAt),
    error: textOrNull(raw.error),
  };
}
