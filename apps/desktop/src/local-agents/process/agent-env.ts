/*
 * The real AgentEnv: programs found like a terminal finds them, children started safely and
 * tracked, so quitting the app can end every one of them (Windows doesn't end a child when its
 * parent exits). The children's PATH includes the folders searched, so a tool installed with npm
 * under nvm finds its `node` even when the app was started from the Dock.
 */
import { accessSync, constants, statSync } from "node:fs";
import { delimiter } from "node:path";
import type { AgentEnv } from "../agents/adapter";
import { findExecutable, readLoginShellPath, searchFolders, type SearchPath } from "./find-executable";
import { runToEnd, startProcess, type RunningProcess } from "./spawn";

export interface AgentEnvOptions {
  platform: NodeJS.Platform;
  env: Record<string, string | undefined>;
  home: string;
  tmpDir: string;
  appVersion: string;
  /** While developing: search only these folders (BOTDESK_AGENTS_PATH). */
  onlyFolders?: string[];
}

const LOGIN_SHELL_MS = 5_000;

export function createAgentEnv(options: AgentEnvOptions): AgentEnv & { stopAll(): Promise<void>; running(): number } {
  const children = new Set<RunningProcess>();
  let childEnv: Record<string, string | undefined> = { ...options.env };
  let search: Promise<SearchPath> | null = null;

  const searchPath = () =>
    (search ??= (async () => {
      if (options.onlyFolders) return { ...searchFolders({ platform: options.platform, env: {}, home: options.home }), folders: options.onlyFolders };
      const loginShellPath =
        options.platform === "win32"
          ? null
          : await readLoginShellPath(options.env.SHELL, async (file, args) => {
              const result = await runToEnd({ command: file, args, env: options.env }, { timeoutMs: LOGIN_SHELL_MS });
              return { code: result.code, stdout: result.stdout };
            });
      const found = searchFolders({ platform: options.platform, env: options.env, home: options.home, loginShellPath });
      const pathKey = Object.keys(options.env).find((key) => key.toUpperCase() === "PATH") ?? "PATH";
      childEnv = { ...options.env, [pathKey]: found.folders.join(options.platform === "win32" ? ";" : delimiter) };
      return found;
    })());

  const isRunnable = (path: string) => {
    try {
      if (!statSync(path).isFile()) return false;
      if (options.platform !== "win32") accessSync(path, constants.X_OK);
      return true;
    } catch {
      return false;
    }
  };

  return {
    platform: options.platform,
    get env() {
      return childEnv;
    },
    tmpDir: options.tmpDir,
    appVersion: options.appVersion,
    async findExecutable(names, reject) {
      return findExecutable(names, await searchPath(), isRunnable, reject);
    },
    spawn(request) {
      const child = startProcess(request, options.platform);
      children.add(child);
      void child.exited.then(() => children.delete(child));
      return child;
    },
    running: () => children.size,
    async stopAll() {
      await Promise.all([...children].map((child) => child.stop()));
    },
  };
}
