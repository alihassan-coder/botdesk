/*
 * Where the command keeps its things: its link and settings in one folder only this person can open,
 * and, once `botdesk link` has run through npx, a copy of the program that doesn't disappear with npx's cache.
 */
import { createHash } from "node:crypto";
import { posix, win32 } from "node:path";
import { Problem } from "./problem";

export interface Places {
  /** Holds everything below that is about the link; only this person can open it. */
  config: string;
  link: string;
  /** Which folder the bots work in (settings-store.ts). */
  settings: string;
  /** Where a running `botdesk run` answers `botdesk status`, and which makes it the only one (live.ts). */
  live: string;
  /** The program's own copy, and the `botdesk` that starts it. */
  program: string;
  launcher: string;
  systemdUnit: string;
  launchAgent: string;
  /** What the launch agent prints; on Linux the journal keeps it. */
  log: string;
}

/** The longest address a Unix socket may have on every system (macOS: 104 with its end mark). */
const SOCKET_MAX = 103;

export function placesFor(platform: NodeJS.Platform, env: Record<string, string | undefined>, home: string): Places {
  const path = platform === "win32" ? win32 : posix;
  const base = (name: string, ...fallback: string[]) => {
    const set = env[name];
    return set && path.isAbsolute(set) ? set : path.join(home, ...fallback);
  };
  const configHome = base("XDG_CONFIG_HOME", ".config");
  const config = path.join(configHome, "botdesk");
  const socket = path.join(config, "live.sock");
  if (platform !== "win32" && Buffer.byteLength(socket) > SOCKET_MAX) throw new Problem(`The folder ${config} has too long a name for BotDesk to work in.`);
  return {
    config,
    link: path.join(config, "botdesk-link.json"),
    settings: path.join(config, "local-agents.json"),
    // Windows has no files for this: a pipe's name is shared by the whole computer, so the folder is in it.
    live: platform === "win32" ? `\\\\.\\pipe\\botdesk-${createHash("sha256").update(config.toLowerCase()).digest("hex").slice(0, 24)}` : socket,
    program: path.join(base("XDG_DATA_HOME", ".local", "share"), "botdesk", "program"),
    launcher: path.join(home, ".local", "bin", "botdesk"),
    systemdUnit: path.join(configHome, "systemd", "user", "botdesk.service"),
    launchAgent: path.join(home, "Library", "LaunchAgents", "dev.botdesk.command.plist"),
    log: path.join(home, "Library", "Logs", "botdesk.log"),
  };
}
