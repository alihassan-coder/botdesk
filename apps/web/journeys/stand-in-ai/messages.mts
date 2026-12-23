/*
 * Anthropic's Messages API, as Claude Code speaks it: streamed text and tool calls
 * (platform.claude.com/docs/en/build-with-claude/streaming), and errors in Anthropic's words
 * (platform.claude.com/docs/en/api/errors).
 */
import type { ServerResponse } from "node:http";
import type { Format } from "./format";
import type { Failure } from "./script";

type Block = { type: string; text?: string; content?: string | Block[] };
export type MessagesRequest = {
  model: string;
  system?: string | Block[];
  messages: { role: string; content: string | Block[] }[];
  tools?: { name: string }[];
  stream?: boolean;
};

const FAILURES: Record<Failure, { status: number; type: string; message: string }> = {
  "wrong-key": { status: 401, type: "authentication_error", message: "invalid x-api-key" },
  "out-of-credit": { status: 402, type: "billing_error", message: "Your credit balance is too low to access the Anthropic API." },
  overloaded: { status: 529, type: "overloaded_error", message: "Overloaded" },
};

/** A prompt of 100 tokens, most of it read from the cache, as in any chat of more than one request. */
const PROMPT = { input_tokens: 10, cache_creation_input_tokens: 20, cache_read_input_tokens: 70 };

/** The text of a message, a tool's result among it. */
const textOf = (content: string | Block[] | undefined): string =>
  typeof content === "string" ? content : (content ?? []).map((block) => block.text ?? textOf(block.content)).join("\n");

/** What came after the model's own last message, without the notes Claude Code adds around it (its environment, reminders). */
function lastHeard(messages: MessagesRequest["messages"]): string {
  const fromPeopleAndTools = messages.slice(messages.findLastIndex((message) => message.role === "assistant") + 1).filter((message) => message.role === "user");
  const blocks = fromPeopleAndTools.flatMap(({ content }): Block[] => (typeof content === "string" ? [{ type: "text", text: content }] : content));
  return textOf(blocks.filter((block) => !block.text?.startsWith("<system-reminder>")));
}

export const messages: Format<MessagesRequest> = {
  hears: ({ system, messages, tools }) => ({
    system: textOf(system),
    words: lastHeard(messages),
    tools: (tools ?? []).map((tool) => tool.name),
  }),

  startReply(response: ServerResponse, { model }) {
    response.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" });
    const send = (type: string, fields: object = {}) => response.write(`event: ${type}\ndata: ${JSON.stringify({ type, ...fields })}\n\n`);
    const id = crypto.randomUUID().slice(0, 8);
    let index = -1;
    let speaking = false;
    let stopReason = "end_turn";
    const open = (block: object) => send("content_block_start", { index: ++index, content_block: block });
    const close = () => send("content_block_stop", { index });

    send("message_start", {
      message: { id: `msg_${id}`, type: "message", role: "assistant", model, content: [], stop_reason: null, stop_sequence: null, usage: { ...PROMPT, output_tokens: 1 } },
    });
    return {
      say(piece) {
        if (!speaking) open({ type: "text", text: "" });
        speaking = true;
        send("content_block_delta", { index, delta: { type: "text_delta", text: piece } });
      },
      use(tool, input) {
        if (speaking) close();
        speaking = false;
        stopReason = "tool_use";
        open({ type: "tool_use", id: `toolu_${id}`, name: tool, input: {} });
        send("content_block_delta", { index, delta: { type: "input_json_delta", partial_json: JSON.stringify(input) } });
        close();
      },
      end() {
        if (speaking) close();
        send("message_delta", { delta: { stop_reason: stopReason, stop_sequence: null }, usage: { output_tokens: 20 } });
        send("message_stop");
        response.end();
      },
    };
  },

  failure(why) {
    const { status, type, message } = FAILURES[why];
    return { status, body: { type: "error", error: { type, message } } };
  },
};
