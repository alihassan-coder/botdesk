/*
 * Finding a local agent's program the way a terminal would: PATH (with PATHEXT on Windows), plus
 * the folders installers usually use, plus, on macOS and Linux, the PATH of the login shell,
 * because apps started from the Dock or a desktop menu don't get the one the terminal has.
 */
import { posix, win32 } from "node:path";

export interface SearchPlaces {
  platform: NodeJS.Platform;
  env: Record<string, string | undefined>;
  home: string;
  /** PATH as the login shell sets it (macOS and Linux), or null when it couldn't be read. */
  loginShellPath?: string | null;
}

/** Where to look and, on Windows, which extensions may run. */
export interface SearchPath {
  platform: NodeJS.Platform;
  folders: string[];
  /** Lowercase, like ".exe"; empty on macOS and Linux. */
  extensions: string[];
}

/** The extensions Node can start (directly, or .cmd/.bat through cmd.exe). Others belong to other programs. */
const STARTABLE = [".com", ".exe", ".bat", ".cmd"];
const MARKER = "__BOTDESK_PATH__";

/** Windows' environment is case-insensitive ("Path" or "PATH"); a copied object isn't. */
function envValue(env: Record<string, string | undefined>, name: string): string | undefined {
  if (env[name] !== undefined) return env[name];
  const key = Object.keys(env).find((k) => k.toLowerCase() === name.toLowerCase());
  return key === undefined ? undefined : env[key];
}

function splitPath(value: string | undefined | null, separator: string): string[] {
  if (!value) return [];
  return value
    .split(separator)
    .map((entry) => entry.trim().replace(/^"(.*)"$/, "$1"))
    .filter(Boolean);
}

export function searchFolders({ platform, env, home, loginShellPath }: SearchPlaces): SearchPath {
  const windows = platform === "win32";
  const path = windows ? win32 : posix;
  const separator = windows ? ";" : ":";
  const folders = [...splitPath(envValue(env, "PATH"), separator)];
  if (windows) {
    const profile = envValue(env, "USERPROFILE") ?? home;
    folders.push(path.join(profile, ".local", "bin"));
    const appData = envValue(env, "APPDATA");
    if (appData) folders.push(path.join(appData, "npm"));
  } else {
    folders.push(...splitPath(loginShellPath, ":"));
    folders.push(
      path.join(home, ".local", "bin"),
      path.join(home, ".npm-global", "bin"),
      "/opt/homebrew/bin",
      "/usr/local/bin",
      path.join(home, ".opencode", "bin"),
      path.join(home, ".claude", "local"),
    );
  }
  const seen = new Set<string>();
  const unique = folders.filter((folder) => {
    const key = windows ? folder.toLowerCase() : folder;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  const extensions = windows
    ? splitPath(envValue(env, "PATHEXT") ?? ".COM;.EXE;.BAT;.CMD", ";")
        .map((ext) => ext.toLowerCase())
        .filter((ext) => STARTABLE.includes(ext))
    : [];
  return { platform, folders: unique, extensions };
}

/**
 * The first of `names` found, as a full path, or null. Each name is looked for in every folder
 * before the next name. `isRunnable` says whether a file exists and may run; `reject` skips
 * candidates that look like the program but aren't (VS Code's copilot shim).
 */
export function findExecutable(
  names: readonly string[],
  search: SearchPath,
  isRunnable: (path: string) => boolean,
  reject?: (path: string) => boolean,
): string | null {
  const path = search.platform === "win32" ? win32 : posix;
  for (const name of names) {
    for (const folder of search.folders) {
      for (const file of candidates(name, search)) {
        const full = path.join(folder, file);
        if (reject?.(full)) continue;
        if (isRunnable(full)) return full;
      }
    }
  }
  return null;
}

function candidates(name: string, search: SearchPath): string[] {
  if (search.platform !== "win32") return [name];
  const lower = name.toLowerCase();
  if (search.extensions.some((ext) => lower.endsWith(ext))) return [name];
  return search.extensions.map((ext) => `${name}${ext}`);
}

/** Runs a program to its end with a time limit; the caller's own (spawn.ts in the app). */
export type RunForOutput = (file: string, args: readonly string[]) => Promise<{ code: number | null; stdout: string }>;

/**
 * PATH as the login shell sets it: `$SHELL -ilc 'printf …'`. The value sits between markers, so
 * whatever a shell profile prints doesn't get in. Null on any failure.
 */
export async function readLoginShellPath(shell: string | undefined, run: RunForOutput): Promise<string | null> {
  if (!shell || !shell.startsWith("/")) return null;
  try {
    const { code, stdout } = await run(shell, ["-ilc", `printf '${MARKER}%s${MARKER}' "$PATH"`]);
    if (code !== 0) return null;
    const match = stdout.match(new RegExp(`${MARKER}(.*?)${MARKER}`, "s"));
    return match?.[1] ? match[1] : null;
  } catch {
    return null;
  }
}
