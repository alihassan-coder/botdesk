/*
 * Everything the command touches outside itself, in one place, so the tests can run it in a home
 * folder and on a system of their own.
 */
import { execFile } from "node:child_process";
import { homedir, hostname, tmpdir, userInfo } from "node:os";
import { join } from "node:path";
import { createAgentEnv } from "../local-agents/process/agent-env";
import type { Fetch } from "../local-agents/server-api";
import { placesFor, type Places } from "./places";
import { programAt, type Program } from "./program";
import type { RunTool } from "./service";

export interface World {
  platform: NodeJS.Platform;
  env: Record<string, string | undefined>;
  home: string;
  uid: number;
  userName: string;
  computerName: string;
  /** The `node` that runs this. */
  execPath: string;
  tmpDir: string;
  program: Program;
  places: Places;
  /** One or more lines for the person. */
  say(text: string): void;
  /** The sentence it ends with when something didn't work. */
  complain(text: string): void;
  fetch: Fetch;
  /** Where an address sends a browser on to; null when it doesn't, or can't be asked. */
  leadsTo(url: string): Promise<string | null>;
  run: RunTool;
  /** Calls `stop` when the person or the system asks this program to end; returns how to stop listening. */
  onStop(stop: () => void): () => void;
}

export type Agents = ReturnType<typeof createAgentEnv>;

export function agentEnv({ platform, env, home, tmpDir, program }: World): Agents {
  return createAgentEnv({ platform, env, home, tmpDir, appVersion: program.version });
}

const SYSTEM_TOOL_MS = 90_000;
const LEADS_TO_MS = 10_000;
/** What a token looks like. It's never printed on purpose; this keeps a mistake from doing it. */
const TOKEN = /bdd_[A-Za-z0-9_-]+/g;

export const withoutToken = (text: string) => text.replace(TOKEN, "bdd_…");

export function realWorld(): World {
  const { username, uid } = userInfo();
  const home = homedir();
  const env = { ...process.env };
  return {
    platform: process.platform,
    env,
    home,
    uid,
    userName: username,
    computerName: hostname(),
    execPath: process.execPath,
    tmpDir: tmpdir(),
    program: programAt(join(__dirname, "..", "..")),
    places: placesFor(process.platform, env, home),
    say: (text) => void process.stdout.write(`${withoutToken(text)}\n`),
    complain: (text) => void process.stderr.write(`${withoutToken(text)}\n`),
    fetch: (input, init) => fetch(input, init),
    async leadsTo(url) {
      try {
        const response = await fetch(url, { method: "HEAD", redirect: "manual", signal: AbortSignal.timeout(LEADS_TO_MS) });
        return response.headers.get("location");
      } catch {
        return null;
      }
    },
    run: (command, args) =>
      new Promise((resolve) => {
        execFile(command, args, { env: process.env, timeout: SYSTEM_TOOL_MS, encoding: "utf8" }, (error, stdout, stderr) => {
          const code = error ? (typeof error.code === "number" ? error.code : error.code === "ENOENT" ? null : 1) : 0;
          resolve({ code, stdout, stderr });
        });
      }),
    onStop(stop) {
      const signals: NodeJS.Signals[] = ["SIGINT", "SIGTERM", "SIGHUP"];
      for (const signal of signals) process.on(signal, stop);
      return () => signals.forEach((signal) => process.off(signal, stop));
    },
  };
}
