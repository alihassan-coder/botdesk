/* How the stand-in talks to a program: one file per format of the AI companies' APIs. Types only. */
import type { ServerResponse } from "node:http";
import type { Failure } from "./script";

/** What the script needs to know of a request, whatever its format. */
export type Heard = {
  /** What the bot was told it is. */
  system: string;
  /** The last thing it was told: one message, or every result of the tools it just used. */
  words: string;
  /** The names of the tools it may use. */
  tools: string[];
};

/** A streamed answer on its way out. */
export type Reply = {
  say(piece: string): void;
  use(tool: string, input: Record<string, unknown>): void;
  end(): void;
};

export type Format<Request> = {
  hears(request: Request): Heard;
  startReply(response: ServerResponse, request: Request): Reply;
  /** How this company words a failure. */
  failure(why: Failure): { status: number; body: unknown };
};
