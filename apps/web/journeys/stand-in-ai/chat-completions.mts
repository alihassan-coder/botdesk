/*
 * OpenAI's Chat Completions API, as BotDesk speaks it with a custom server and OpenCode with a company of
 * the person's own: streamed, and whole for the calls that don't stream.
 */
import type { ServerResponse } from "node:http";
import type { Format } from "./format";
import type { Answer, Failure } from "./script";

type ChatMessage = { role: string; content?: string | { text?: string }[] | null };
export type ChatRequest = {
  model: string;
  messages: ChatMessage[];
  stream?: boolean;
  stream_options?: { include_usage?: boolean };
  tools?: { function: { name: string } }[];
};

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

const USAGE = { prompt_tokens: 100, completion_tokens: 20, total_tokens: 120 };

const textOf = ({ content }: ChatMessage) =>
  typeof content === "string" ? content : (content ?? []).map((part) => part.text ?? "").join("");

function lastHeard(messages: ChatMessage[]): string {
  const last = messages.at(-1);
  if (!last) return "";
  if (last.role !== "tool") return textOf(last);
  const results = messages.slice(messages.findLastIndex((message) => message.role !== "tool") + 1);
  return results.map(textOf).join("\n");
}

const toolCall = (tool: string, input: Record<string, unknown>) => ({
  id: `call_${crypto.randomUUID().slice(0, 8)}`,
  type: "function",
  function: { name: tool, arguments: JSON.stringify(input) },
});

export const chatCompletions: Format<ChatRequest> = {
  hears({ messages, tools }) {
    const system = messages.find((message) => message.role === "system");
    return { system: system ? textOf(system) : "", words: lastHeard(messages), tools: (tools ?? []).map((tool) => tool.function.name) };
  },

  startReply(response: ServerResponse, { model, stream_options }) {
    response.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" });
    const common = { id: "chatcmpl-stand-in", object: "chat.completion.chunk", created: 1, model };
    const send = (chunk: object) => response.write(`data: ${JSON.stringify({ ...common, ...chunk })}\n\n`);
    const delta = (change: object, finish: string | null = null) => send({ choices: [{ index: 0, delta: change, finish_reason: finish }] });
    let finish = "stop";
    delta({ role: "assistant", content: "" });
    return {
      say: (piece) => void delta({ content: piece }),
      use(tool, input) {
        finish = "tool_calls";
        delta({ tool_calls: [{ index: 0, ...toolCall(tool, input) }] });
      },
      end() {
        delta({}, finish);
        if (stream_options?.include_usage) send({ choices: [], usage: USAGE });
        response.end("data: [DONE]\n\n");
      },
    };
  },

  failure(why) {
    const { status, type, code, message } = FAILURES[why];
    return { status, body: { error: { message, type, code, param: null } } };
  },
};

/** The answer to a call that doesn't stream. */
export function wholeAnswer({ model }: ChatRequest, answer: Answer) {
  const message =
    "use" in answer
      ? { role: "assistant", content: null, tool_calls: [toolCall(answer.use, answer.with)] }
      : { role: "assistant", content: "say" in answer ? (answer.first ?? "") + answer.say : "" };
  const choice = { index: 0, message, finish_reason: "use" in answer ? "tool_calls" : "stop" };
  return { id: "chatcmpl-stand-in", object: "chat.completion", created: 1, model, choices: [choice], usage: USAGE };
}
