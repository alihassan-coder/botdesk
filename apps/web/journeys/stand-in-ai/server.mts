/*
 * A stand-in for an AI company, for the journeys (`pnpm test:journeys`): the part of OpenAI's API
 * that BotDesk uses with a custom server (list the models, chat with or without streaming),
 * answering from a script instead of a model. No secret, no internet, no dependency:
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
import type { Account, Answer, Failure } from "./script";

type OpenAccount = Account & { carryOn: () => void; untilCarryOn: Promise<void> };
type ChatMessage = { role: string; content?: string | { text?: string }[] | null };
type ChatRequest = {
  model: string;
  messages: ChatMessage[];
  stream?: boolean;
  stream_options?: { include_usage?: boolean };
  tools?: { function: { name: string } }[];
};

const MODELS = ["stand-in-large", "stand-in-small"];
const PORT = Number(process.argv[2] ?? 8199);
const PACE_MS = 15; // between two pieces of a streamed answer

/** Failures as OpenAI words them (developers.openai.com/api/docs/guides/error-codes). */
const FAILURES: Record<Failure, { status: number; type: string; code: string; message: string }> = {
  "wrong-key": { status: 401, type: "invalid_request_error", code: "invalid_api_key", message: "Incorrect API key provided." },
  "out-of-credit": {
    status: 429,
    type: "insufficient_quota",
    code: "insufficient_quota",
    message: "You exceeded your current quota, please check your plan and billing details.",
  },
  overloaded: { status: 503, type: "server_error", code: "server_overloaded", message: "The engine is currently overloaded." },
};

const accounts = new Map<string, OpenAccount>();

function openAccount(account: Account): OpenAccount {
  let carryOn = () => {};
  const untilCarryOn = new Promise<void>((resolve) => (carryOn = resolve));
  return { ...account, carryOn, untilCarryOn };
}

const textOf = ({ content }: ChatMessage) =>
  typeof content === "string" ? content : (content ?? []).map((part) => part.text ?? "").join("");

/** The last thing the bot was told: one message, or every result of the tools it just used. */
function lastHeard(messages: ChatMessage[]): string {
  const last = messages.at(-1);
  if (!last) return "";
  if (last.role !== "tool") return textOf(last);
  const results = messages.slice(messages.findLastIndex((message) => message.role !== "tool") + 1);
  return results.map(textOf).join("\n");
}

/** Every bot is told its own name first (runtime/prompt.py). */
function botName(messages: ChatMessage[]): string {
  const system = messages.find((message) => message.role === "system");
  return /^You are (.+?), a bot on a team in BotDesk\./.exec(system ? textOf(system) : "")?.[1] ?? "";
}

function answerFor(account: OpenAccount, request: ChatRequest): Answer {
  if (account.refused) return { fail: account.refused };
  const heard = lastHeard(request.messages);
  const bot = botName(request.messages);
  const cue = account.script.find((line) => heard.includes(line.hears) && (!line.bot || line.bot === bot));
  if (!cue) return { say: `The stand-in AI has no line for: ${heard.slice(0, 300)}` };
  const answer = cue.then;
  const offered = (request.tools ?? []).map((tool) => tool.function.name);
  if ("use" in answer && !offered.includes(answer.use)) {
    return { say: `The stand-in AI was told to use ${answer.use}, but was only offered: ${offered.join(", ") || "no tools"}.` };
  }
  return answer;
}

function sendJson(response: ServerResponse, status: number, body: unknown) {
  response.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify(body));
}

function sendFailure(response: ServerResponse, failure: Failure) {
  const { status, type, code, message } = FAILURES[failure];
  sendJson(response, status, { error: { message, type, code, param: null } });
}

const USAGE = { prompt_tokens: 100, completion_tokens: 20, total_tokens: 120 };

function toolCall(answer: Extract<Answer, { use: string }>) {
  return {
    id: `call_${crypto.randomUUID().slice(0, 8)}`,
    type: "function",
    function: { name: answer.use, arguments: JSON.stringify(answer.with) },
  };
}

async function streamAnswer(response: ServerResponse, request: ChatRequest, answer: Answer, account: OpenAccount) {
  response.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" });
  const common = { id: "chatcmpl-stand-in", object: "chat.completion.chunk", created: 1, model: request.model };
  const send = (chunk: object) => response.write(`data: ${JSON.stringify({ ...common, ...chunk })}\n\n`);
  const delta = (change: object, finish: string | null = null) =>
    send({ choices: [{ index: 0, delta: change, finish_reason: finish }] });
  const speak = async (words: string) => {
    for (const piece of words.match(/\s*\S+\s*/g) ?? []) {
      if (response.destroyed) return; // the bot was stopped
      delta({ content: piece });
      await sleep(PACE_MS);
    }
  };

  delta({ role: "assistant", content: "" });
  if ("use" in answer) {
    delta({ tool_calls: [{ index: 0, ...toolCall(answer) }] });
    delta({}, "tool_calls");
  } else if ("say" in answer) {
    if (answer.first) {
      await speak(answer.first);
      await account.untilCarryOn;
    }
    await speak(answer.say);
    delta({}, "stop");
  }
  if (request.stream_options?.include_usage) send({ choices: [], usage: USAGE });
  response.end("data: [DONE]\n\n");
}

function sendWholeAnswer(response: ServerResponse, request: ChatRequest, answer: Answer) {
  const message =
    "use" in answer
      ? { role: "assistant", content: null, tool_calls: [toolCall(answer)] }
      : { role: "assistant", content: "say" in answer ? (answer.first ?? "") + answer.say : "" };
  const choice = { index: 0, message, finish_reason: "use" in answer ? "tool_calls" : "stop" };
  sendJson(response, 200, {
    id: "chatcmpl-stand-in",
    object: "chat.completion",
    created: 1,
    model: request.model,
    choices: [choice],
    usage: USAGE,
  });
}

async function readJson(request: IncomingMessage): Promise<unknown> {
  let body = "";
  for await (const chunk of request.setEncoding("utf8")) body += chunk;
  return JSON.parse(body || "null");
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

  const account = accounts.get(request.headers.authorization?.replace(/^Bearer /, "") ?? "");
  if (!account) return sendFailure(response, "wrong-key");
  if (pathname === "/v1/models") {
    if (account.refused === "wrong-key") return sendFailure(response, "wrong-key");
    return sendJson(response, 200, { object: "list", data: MODELS.map((id) => ({ id, object: "model" })) });
  }
  if (pathname !== "/v1/chat/completions" || request.method !== "POST") return sendJson(response, 404, { error: { message: "Not found" } });

  const chat = (await readJson(request)) as ChatRequest;
  const answer = answerFor(account, chat);
  console.log(`${botName(chat.messages) || "BotDesk"} heard ${JSON.stringify(lastHeard(chat.messages).slice(0, 200))} -> ${JSON.stringify(answer)}`);
  if (answer.waitMs) await sleep(answer.waitMs);
  if ("fail" in answer) return sendFailure(response, answer.fail);
  if (chat.stream) return streamAnswer(response, chat, answer, account);
  sendWholeAnswer(response, chat, answer);
}

createServer((request, response) => {
  serve(request, response).catch((error: unknown) => {
    console.error(error);
    if (response.headersSent) response.destroy();
    else sendJson(response, 500, { error: { message: String(error) } });
  });
}).listen(PORT, "127.0.0.1", () => console.log(`The stand-in AI company is open on http://127.0.0.1:${PORT}`));
