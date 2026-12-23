/*
 * A stand-in for an AI company, for the journeys (`pnpm test:journeys`), answering from a script instead
 * of a model. It speaks the part of each company's API that the programs in the journeys use, one file per
 * format: OpenAI's Chat Completions (BotDesk with a custom server, OpenCode) and Responses (Codex), and
 * Anthropic's Messages (Claude Code). No secret, no internet, no dependency:
 *
 *   node journeys/stand-in-ai/server.mts [port]
 *
 * Only ever part of the tests: nothing in src/ imports it, it listens on this machine alone, and
 * BotDesk calls a private address like this one only where ALLOW_PRIVATE_MODEL_URLS is on.
 *
 * A journey opens an account with `PUT /stand-in/accounts/<key>` (see script.ts), then uses that key.
 */
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { setTimeout as sleep } from "node:timers/promises";
import { chatCompletions, wholeAnswer, type ChatRequest } from "./chat-completions.mts";
import type { Format, Heard } from "./format";
import { messages, type MessagesRequest } from "./messages.mts";
import { responses, type ResponsesRequest } from "./responses.mts";
import type { Account, Answer } from "./script";

type OpenAccount = Account & { carryOn: () => void; untilCarryOn: Promise<void> };

const MODELS = ["stand-in-large", "stand-in-small"];
const PORT = Number(process.argv[2] ?? 8199);
const PACE_MS = 15; // between two pieces of a streamed answer

const accounts = new Map<string, OpenAccount>();

function openAccount(account: Account): OpenAccount {
  let carryOn = () => {};
  const untilCarryOn = new Promise<void>((resolve) => (carryOn = resolve));
  return { ...account, carryOn, untilCarryOn };
}

/** Every bot that runs in BotDesk is told its own name first (runtime/prompt.py). */
const botName = ({ system }: Heard) => /^You are (.+?), a bot on a team in BotDesk\./.exec(system)?.[1] ?? "";

function answerFor(account: OpenAccount, heard: Heard): Answer {
  if (account.refused) return { fail: account.refused };
  const bot = botName(heard);
  const cue = account.script.find((line) => heard.words.includes(line.hears) && (!line.bot || line.bot === bot));
  if (!cue) return { say: `The stand-in AI has no line for: ${heard.words.slice(0, 300)}` };
  const answer = cue.then;
  if ("use" in answer && !heard.tools.includes(answer.use)) {
    return { say: `The stand-in AI was told to use ${answer.use}, but was only offered: ${heard.tools.join(", ") || "no tools"}.` };
  }
  return answer;
}

function sendJson(response: ServerResponse, status: number, body: unknown) {
  response.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify(body));
}

async function readJson(request: IncomingMessage): Promise<unknown> {
  let body = "";
  for await (const chunk of request.setEncoding("utf8")) body += chunk;
  return JSON.parse(body || "null");
}

/** Answers one request for the model's words, in the format it came in. */
async function converse<Request extends { stream?: boolean }>(
  format: Format<Request>,
  account: OpenAccount,
  request: Request,
  response: ServerResponse,
  whole?: (request: Request, answer: Answer) => unknown,
) {
  const heard = format.hears(request);
  const answer = answerFor(account, heard);
  console.log(`${botName(heard) || "BotDesk"} heard ${JSON.stringify(heard.words.slice(0, 200))} -> ${JSON.stringify(answer)}`);
  if (answer.waitMs) await sleep(answer.waitMs);
  if ("fail" in answer) {
    const { status, body } = format.failure(answer.fail);
    return sendJson(response, status, body);
  }
  if (!request.stream) {
    if (whole) return sendJson(response, 200, whole(request, answer));
    return sendJson(response, 400, { error: { message: "The stand-in AI only streams here." } });
  }
  const reply = format.startReply(response, request);
  const speak = async (words: string) => {
    for (const piece of words.match(/\s*\S+\s*/g) ?? []) {
      if (response.destroyed) return; // the bot was stopped
      reply.say(piece);
      await sleep(PACE_MS);
    }
  };
  if ("use" in answer) reply.use(answer.use, answer.with);
  else {
    if (answer.first) {
      await speak(answer.first);
      await account.untilCarryOn;
    }
    await speak(answer.say);
  }
  reply.end();
}

/** The journeys' own side: open or change an account, or let a held answer carry on. */
async function manage(request: IncomingMessage, response: ServerResponse, path: string) {
  const [, key, action] = /^\/stand-in\/accounts\/([^/]+)(?:\/(.+))?$/.exec(path) ?? [];
  if (request.method === "PUT" && key && !action) {
    accounts.get(key)?.carryOn(); // nothing stays held by a script that's gone
    accounts.set(key, openAccount((await readJson(request)) as Account));
    return sendJson(response, 200, { ok: true });
  }
  if (request.method === "POST" && key && action === "carry-on") {
    accounts.get(key)?.carryOn();
    return sendJson(response, 200, { ok: true });
  }
  sendJson(response, 404, { error: "PUT /stand-in/accounts/<key>, or POST /stand-in/accounts/<key>/carry-on" });
}

async function serve(request: IncomingMessage, response: ServerResponse) {
  const { pathname } = new URL(request.url ?? "/", "http://stand-in");
  if (pathname === "/") return sendJson(response, 200, { status: "ok" });
  if (pathname.startsWith("/stand-in/")) return manage(request, response, pathname);
  // Codex would rather talk over a WebSocket, and takes this answer for "use HTTP".
  if (request.headers.upgrade) return sendJson(response, 426, { error: { message: "The stand-in AI has no WebSocket." } });

  const key = request.headers["x-api-key"] ?? request.headers.authorization?.replace(/^Bearer /, "") ?? "";
  const account = accounts.get(String(key));
  if (!account || (pathname === "/v1/models" && account.refused === "wrong-key")) {
    const { status, body } = (pathname === "/v1/messages" ? messages : chatCompletions).failure("wrong-key");
    return sendJson(response, status, body);
  }
  if (pathname === "/v1/models") return sendJson(response, 200, { object: "list", data: MODELS.map((id) => ({ id, object: "model" })) });
  if (request.method === "POST" && pathname === "/v1/chat/completions") {
    return converse(chatCompletions, account, (await readJson(request)) as ChatRequest, response, wholeAnswer);
  }
  if (request.method === "POST" && pathname === "/v1/messages") return converse(messages, account, (await readJson(request)) as MessagesRequest, response);
  if (request.method === "POST" && pathname === "/v1/responses") return converse(responses, account, (await readJson(request)) as ResponsesRequest, response);
  sendJson(response, 404, { error: { message: "Not found" } });
}

createServer((request, response) => {
  serve(request, response).catch((error: unknown) => {
    console.error(error);
    if (response.headersSent) response.destroy();
    else sendJson(response, 500, { error: { message: String(error) } });
  });
}).listen(PORT, "127.0.0.1", () => console.log(`The stand-in AI company is open on http://127.0.0.1:${PORT}`));
