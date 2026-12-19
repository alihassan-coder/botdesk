import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { AgentEnv, TurnIO } from "../../src/local-agents/agents/adapter";
import { startProcess } from "../../src/local-agents/process/spawn";
import type { LocalTurn, PermissionAsk, PermissionDecision, TurnEvent } from "../../src/local-agents/types";

export const FIXTURES = join(__dirname, "fixtures");

/** A program "installed" at `path`, which is really one of the fake programs in fixtures/. */
export interface FakeProgram {
  path: string;
  fixture?: string;
}

/**
 * An AgentEnv whose programs are the fake ones: `findExecutable` answers from `programs`, and
 * `spawn` starts the fixture with Node, as a real child process, with the adapter's arguments.
 */
export function fakeEnv(programs: Record<string, FakeProgram>, env: Record<string, string> = {}): AgentEnv & { spawned: { command: string; args: readonly string[]; cwd?: string }[] } {
  const spawned: { command: string; args: readonly string[]; cwd?: string }[] = [];
  return {
    platform: process.platform,
    env: { PATH: process.env.PATH, SystemRoot: process.env.SystemRoot, ...env },
    tmpDir: tmpdir(),
    appVersion: "0.2.0",
    spawned,
    async findExecutable(names, reject) {
      for (const name of names) {
        const program = programs[name];
        if (program && !reject?.(program.path)) return program.path;
      }
      return null;
    },
    spawn(request) {
      spawned.push({ command: request.command, args: request.args, cwd: request.cwd });
      const program = Object.values(programs).find((p) => p.path === request.command);
      if (!program?.fixture) throw new Error(`No fake program at ${request.command}`);
      return startProcess({ ...request, command: process.execPath, args: [join(FIXTURES, program.fixture), ...request.args] });
    },
  };
}

/** A file the fake programs append what they received to, one JSON object per line. */
export function recorder() {
  const dir = mkdtempSync(join(tmpdir(), "botdesk-record-"));
  const file = join(dir, "record.jsonl");
  return {
    file,
    lines(): Record<string, unknown>[] {
      try {
        return readFileSync(file, "utf8")
          .split("\n")
          .filter(Boolean)
          .map((line) => JSON.parse(line) as Record<string, unknown>);
      } catch {
        return [];
      }
    },
    remove: () => rmSync(dir, { recursive: true, force: true }),
  };
}

/** A TurnIO that keeps what the adapter emitted and answers permission questions with `decide`. */
export function fakeIO(decide: (ask: PermissionAsk, withdrawn?: AbortSignal) => Promise<PermissionDecision> | PermissionDecision = () => ({ decision: "allow" })) {
  const events: TurnEvent[] = [];
  const asks: PermissionAsk[] = [];
  const controller = new AbortController();
  const io: TurnIO = {
    emit: (event) => events.push(event),
    askPermission: async (ask, withdrawn) => {
      asks.push(ask);
      return decide(ask, withdrawn);
    },
    signal: controller.signal,
  };
  return {
    io,
    events,
    asks,
    abort: () => controller.abort(),
    text: () =>
      events
        .filter((e): e is Extract<TurnEvent, { type: "text" }> => e.type === "text")
        .map((e) => e.text)
        .join(""),
    steps: () => events.filter((e): e is Extract<TurnEvent, { type: "step" }> => e.type === "step"),
  };
}

export function localTurn(fields: Partial<LocalTurn> = {}): LocalTurn {
  return {
    id: "turn-1",
    runId: "run-1",
    orgId: "org-1",
    threadId: "thread-1",
    bot: { id: "bot-1", name: "Coder", handle: "coder" },
    agent: "claude-code",
    model: "default",
    instructions: "You fix bugs.",
    prompt: "[Ali] fix the failing test\n\nYou are @coder, a bot in BotDesk.",
    resumeSessionId: null,
    securityLevel: "ask-before-acting",
    maxSeconds: 3600,
    createdAt: "2026-12-18T10:00:00Z",
    ...fields,
  };
}

export function tempFolder(prefix = "botdesk-bot-") {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  return { dir, remove: () => rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }) };
}

/** Short limits so tests of stuck programs end quickly. */
export const QUICK = { versionMs: 5_000, signInMs: 1_500, probeMs: 5_000 };
