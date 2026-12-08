import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";

/** Where and how big the window was, to open it there again. */
export interface WindowBounds {
  x?: number;
  y?: number;
  width: number;
  height: number;
  maximized?: boolean;
}

/** What the app remembers on this computer, in settings.json in its user-data folder. */
export interface Settings {
  /** The BotDesk server's origin, saved once the connect screen checked it. */
  serverUrl?: string;
  bounds?: WindowBounds;
  /** Off until the person turns it on from the tray menu. */
  startAtLogin?: boolean;
  /** The "still running in the tray" tip was shown once. */
  trayTipShown?: boolean;
}

const isNumber = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** Reads the settings, keeping only fields of the right type. A missing or broken file means none. */
export function loadSettings(file: string): Settings {
  let raw: unknown;
  try {
    raw = JSON.parse(readFileSync(file, "utf8"));
  } catch {
    return {};
  }
  if (typeof raw !== "object" || raw === null) return {};
  const r = raw as Record<string, unknown>;
  const settings: Settings = {};
  if (typeof r.serverUrl === "string") settings.serverUrl = r.serverUrl;
  if (typeof r.startAtLogin === "boolean") settings.startAtLogin = r.startAtLogin;
  if (typeof r.trayTipShown === "boolean") settings.trayTipShown = r.trayTipShown;
  const b = r.bounds as Record<string, unknown> | undefined;
  if (b && isNumber(b.width) && isNumber(b.height)) {
    settings.bounds = { width: b.width, height: b.height, maximized: b.maximized === true };
    if (isNumber(b.x) && isNumber(b.y)) Object.assign(settings.bounds, { x: b.x, y: b.y });
  }
  return settings;
}

/** Writes the settings whole: to a temporary file first, so a crash never leaves half a file. */
export function saveSettings(file: string, settings: Settings): void {
  try {
    mkdirSync(dirname(file), { recursive: true });
    const temp = `${file}.tmp`;
    writeFileSync(temp, JSON.stringify(settings, null, 2), "utf8");
    renameSync(temp, file);
  } catch (error) {
    console.error("[botdesk] Couldn't save settings:", error);
  }
}
