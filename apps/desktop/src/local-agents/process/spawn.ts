/*
 * Starting local agents' programs safely (contract, "Safety in the app"): a fixed program with an
 * argument list, never a shell; Windows `.cmd`/`.bat` launchers (which Node refuses to start
 * directly) through cmd.exe with every argument quoted and checked; a stop that ends the whole
 * process tree; and time limits on everything that runs to its end.
 */
import { execFile, spawn, type ChildProcess } from "node:child_process";
import { win32 } from "node:path";
import { PassThrough, type Readable, type Writable } from "node:stream";

export interface SpawnRequest {
  /** The program's full path, as find-executable found it. */
  command: string;
  args: readonly string[];
  cwd?: string;
  env: Record<string, string | undefined>;
}

export interface LaunchPlan {
  file: string;
  args: string[];
  windowsVerbatimArguments: boolean;
}

export class UnsafeArgumentError extends Error {
  constructor(arg: string) {
    super(`This value can't be passed safely to a Windows launcher: ${JSON.stringify(arg.slice(0, 60))}`);
    this.name = "UnsafeArgumentError";
  }
}

/** Characters cmd.exe still reads inside double quotes (%VAR%, !VAR!, ^), quotes themselves, and control characters. */
const UNSAFE_FOR_CMD = /["%!^\u0000-\u001f\u007f]/;

/**
 * One argument for a cmd.exe command line: in double quotes, with trailing backslashes doubled so
 * the program's own parser doesn't read `\"` as a quote. Anything cmd.exe would still expand or
 * split inside quotes is refused instead of escaped.
 */
export function quoteForCmd(arg: string): string {
  if (UNSAFE_FOR_CMD.test(arg)) throw new UnsafeArgumentError(arg);
  return `"${arg.replace(/(\\+)$/, "$1$1")}"`;
}

const LAUNCHER = /\.(cmd|bat)$/i;

/** How to start `request`: directly, or a Windows launcher through `cmd.exe /d /s /v:off /c "…"`. */
export function planLaunch(request: Pick<SpawnRequest, "command" | "args">, platform: NodeJS.Platform = process.platform, systemRoot = defaultSystemRoot()): LaunchPlan {
  if (platform === "win32" && LAUNCHER.test(request.command)) {
    const line = [request.command, ...request.args].map(quoteForCmd).join(" ");
    // /d: no AutoRun commands; /s: strip just the outer quotes; /v:off: no !delayed! expansion.
    return { file: win32.join(systemRoot, "System32", "cmd.exe"), args: ["/d", "/s", "/v:off", "/c", `"${line}"`], windowsVerbatimArguments: true };
  }
  return { file: request.command, args: [...request.args], windowsVerbatimArguments: false };
}

function defaultSystemRoot(): string {
  return process.env.SystemRoot ?? process.env.SYSTEMROOT ?? "C:\\Windows";
}

export interface Exit {
  code: number | null;
  signal: NodeJS.Signals | null;
  /** Set when the program couldn't start at all. */
  error?: string;
}

export interface RunningProcess {
  readonly pid: number | undefined;
  readonly stdin: Writable;
  readonly stdout: Readable;
  readonly stderr: Readable;
  readonly exited: Promise<Exit>;
  hasExited(): boolean;
  /** Ends the program and everything it started; resolves once it's gone (or after a time limit). */
  stop(): Promise<void>;
}

const STOP_GRACE_MS = 2_000;
const STOP_WAIT_MS = 5_000;

/** Starts a program with pipes for stdin, stdout and stderr. Throws only UnsafeArgumentError. */
export function startProcess(request: SpawnRequest, platform: NodeJS.Platform = process.platform): RunningProcess {
  const plan = planLaunch(request, platform);
  const env = Object.fromEntries(Object.entries(request.env).filter((entry): entry is [string, string] => typeof entry[1] === "string"));
  let child: ChildProcess;
  try {
    child = spawn(plan.file, plan.args, {
      cwd: request.cwd,
      env,
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
      windowsVerbatimArguments: plan.windowsVerbatimArguments,
      // Its own process group elsewhere, so stop() can end the whole tree.
      detached: platform !== "win32",
      shell: false,
    });
  } catch (error) {
    // spawn() throws synchronously for some failures (EINVAL); the caller sees an exit, as for ENOENT.
    return notStarted(error instanceof Error ? error.message : String(error));
  }
  let done = false;
  const exited = new Promise<Exit>((resolve) => {
    child.once("error", (error) => {
      if (child.pid === undefined) resolve({ code: null, signal: null, error: error.message });
    });
    child.once("close", (code, signal) => resolve({ code, signal }));
  }).then((exit) => {
    done = true;
    return exit;
  });
  // A program that ends early makes writes fail (EPIPE): that's reported by `exited`, not thrown.
  child.stdin?.on("error", () => undefined);
  child.stdout?.on("error", () => undefined);
  child.stderr?.on("error", () => undefined);

  const stop = async () => {
    if (done || child.pid === undefined) return;
    if (platform === "win32") {
      await killWindowsTree(child.pid);
    } else {
      signalGroup(child.pid, "SIGTERM");
      await Promise.race([exited, delay(STOP_GRACE_MS)]);
      if (!done) signalGroup(child.pid, "SIGKILL");
    }
    await Promise.race([exited, delay(STOP_WAIT_MS)]);
  };

  return {
    pid: child.pid,
    stdin: child.stdin as Writable,
    stdout: child.stdout as Readable,
    stderr: child.stderr as Readable,
    exited,
    hasExited: () => done,
    stop,
  };
}

function notStarted(error: string): RunningProcess {
  const [stdin, stdout, stderr] = [new PassThrough(), new PassThrough(), new PassThrough()];
  stdout.end();
  stderr.end();
  return { pid: undefined, stdin, stdout, stderr, exited: Promise.resolve({ code: null, signal: null, error }), hasExited: () => true, stop: async () => undefined };
}

function signalGroup(pid: number, signal: NodeJS.Signals): void {
  try {
    process.kill(-pid, signal);
  } catch {
    try {
      process.kill(pid, signal);
    } catch {
      // already gone
    }
  }
}

function killWindowsTree(pid: number): Promise<void> {
  return new Promise((resolve) => {
    execFile(win32.join(defaultSystemRoot(), "System32", "taskkill.exe"), ["/pid", String(pid), "/T", "/F"], { windowsHide: true, timeout: 10_000 }, () => resolve());
  });
}

export function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms).unref?.());
}

export interface RunResult {
  code: number | null;
  stdout: string;
  stderr: string;
  timedOut: boolean;
  error?: string;
}

const MAX_OUTPUT = 1_000_000;

/** Runs a program to its end: `input` on stdin, output collected (up to 1 MB each), stopped after `timeoutMs`. */
export async function runToEnd(
  request: SpawnRequest,
  { timeoutMs, input }: { timeoutMs: number; input?: string },
  start: (request: SpawnRequest) => RunningProcess = startProcess,
): Promise<RunResult> {
  const running = start(request);
  let stdout = "";
  let stderr = "";
  running.stdout.setEncoding("utf8").on("data", (chunk: string) => {
    if (stdout.length < MAX_OUTPUT) stdout += chunk;
  });
  running.stderr.setEncoding("utf8").on("data", (chunk: string) => {
    if (stderr.length < MAX_OUTPUT) stderr += chunk;
  });
  running.stdin.end(input ?? "");
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    void running.stop();
  }, timeoutMs);
  const exit = await running.exited;
  clearTimeout(timer);
  return { code: timedOut ? null : exit.code, stdout, stderr, timedOut, ...(exit.error ? { error: exit.error } : {}) };
}
