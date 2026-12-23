/*
 * One `botdesk run` at a time, and how it's doing. The running one listens at an address in the
 * link's folder: a second one can't have it, and `botdesk status` asks there instead of the server
 * (a call to the server would make a computer look connected that isn't). It answers with its state,
 * which never holds the token, and listens to nothing. When the program dies, so does the address.
 */
import { rmSync } from "node:fs";
import { connect, createServer, type Server } from "node:net";
import type { Connection, DetectedAgent } from "../local-agents/types";

export interface LiveState {
  version: string;
  pid: number;
  /** Started by the system (`botdesk start`), not in someone's terminal. */
  service: boolean;
  connection: Connection;
  /** The tools are being checked. */
  detecting: boolean;
  agents: DetectedAgent[];
  /** How many turns run here now. */
  turns: number;
  /** A newer version than this one, when there is one. */
  newer: string | null;
}

const ANSWER_MS = 3_000;
const MAX_ANSWER = 1_000_000;

/** Becomes the one that runs here; null when another one does. */
export async function holdLive(address: string, state: () => LiveState): Promise<{ release(): Promise<void> } | null> {
  const first = await listen(address, state);
  if (first) return first;
  if ((await askLive(address)) !== "nobody") return null;
  // Its program was killed and left the address behind (a file; Windows has nothing to clean up).
  if (process.platform !== "win32") rmSync(address, { force: true });
  return listen(address, state);
}

/** The running one's state; "nobody" when none runs, "silent" when one does and doesn't answer. */
export function askLive(address: string): Promise<LiveState | "nobody" | "silent"> {
  return new Promise((resolve) => {
    let text = "";
    const socket = connect(address);
    const done = (answer: LiveState | "nobody" | "silent") => {
      clearTimeout(timer);
      socket.destroy();
      resolve(answer);
    };
    const timer = setTimeout(() => done("silent"), ANSWER_MS);
    socket.setEncoding("utf8");
    socket.on("data", (chunk: string) => {
      text += chunk;
      if (text.length > MAX_ANSWER) done("silent");
    });
    socket.on("end", () => {
      try {
        done(JSON.parse(text) as LiveState);
      } catch {
        done("silent");
      }
    });
    socket.on("error", (error: NodeJS.ErrnoException) => done(error.code === "ENOENT" || error.code === "ECONNREFUSED" ? "nobody" : "silent"));
  });
}

function listen(address: string, state: () => LiveState): Promise<{ release(): Promise<void> } | null> {
  return new Promise((resolve, reject) => {
    const server: Server = createServer((socket) => {
      socket.on("error", () => undefined);
      socket.end(JSON.stringify(state()));
    });
    server.once("error", (error: NodeJS.ErrnoException) => (error.code === "EADDRINUSE" || error.code === "EACCES" ? resolve(null) : reject(error)));
    server.listen(address, () => {
      server.on("error", () => undefined);
      resolve({ release: () => new Promise((closed) => server.close(() => closed())) });
    });
  });
}
