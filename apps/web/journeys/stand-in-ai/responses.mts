/*
 * OpenAI's Responses API, as Codex speaks it: streamed text and tool calls. The events are the ones Codex reads
 * (codex-rs/codex-api/src/sse/responses.rs in github.com/openai/codex).
 */
import type { ServerResponse } from "node:http";
import { chatCompletions } from "./chat-completions.mts";
import type { Format } from "./format";

type Part = { text?: string };
type Tool = { type: string; name?: string; tools?: Tool[] };
type Item = { type?: string; role?: string; content?: string | Part[]; output?: string | Part[]; tools?: Tool[] };
export type ResponsesRequest = { model: string; instructions?: string; input: Item[]; tools?: Tool[]; stream?: boolean };

const textOf = (content: string | Part[] | undefined) => (typeof content === "string" ? content : (content ?? []).map((part) => part.text ?? "").join("\n"));

/** What came after the model's own last words or calls: a person's message, or the results of its calls. */
function lastHeard(input: Item[]): string {
  const itsOwn = (item: Item) => item.role === "assistant" || Boolean(item.type?.endsWith("_call"));
  const last = input.slice(input.findLastIndex(itsOwn) + 1).filter((item) => item.role !== "developer");
  return last.map((item) => textOf(item.output ?? item.content)).filter((words) => !words.startsWith("<environment_context>")).join("\n");
}

/** Every tool on offer, out of its namespace. Codex's newer models get theirs in the input, not in `tools`. */
const offered = ({ tools = [], input }: ResponsesRequest) =>
  [...tools, ...input.flatMap((item) => item.tools ?? [])].flatMap(({ tools: inside, ...tool }) => inside?.map((one) => ({ ...one, namespace: tool.name })) ?? [{ ...tool, namespace: undefined }]);

export const responses: Format<ResponsesRequest> = {
  hears: (request) => ({
    system: [request.instructions, ...request.input.filter((item) => item.role === "developer").map((item) => textOf(item.content))].join("\n"),
    words: lastHeard(request.input),
    tools: offered(request).map((tool) => tool.name ?? tool.type),
  }),

  startReply(response: ServerResponse, request) {
    response.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" });
    const id = crypto.randomUUID().slice(0, 8);
    const send = (type: string, fields: object) => response.write(`event: ${type}\ndata: ${JSON.stringify({ type, ...fields })}\n\n`);
    const output: object[] = [];
    let words: string | null = null;
    const message = (status: string, content: object[]) => ({ type: "message", id: `msg_${id}`, status, role: "assistant", content });
    const add = (item: object) => send("response.output_item.added", { output_index: output.length, item });
    const done = (item: object) => {
      send("response.output_item.done", { output_index: output.length, item });
      output.push(item);
    };
    const finishWords = () => {
      if (words !== null) done(message("completed", [{ type: "output_text", text: words, annotations: [] }]));
      words = null;
    };

    send("response.created", { response: { id: `resp_${id}`, object: "response", status: "in_progress", model: request.model, output: [] } });
    return {
      say(piece) {
        if (words === null) add(message("in_progress", []));
        words = (words ?? "") + piece;
        send("response.output_text.delta", { item_id: `msg_${id}`, output_index: output.length, content_index: 0, delta: piece });
      },
      use(name, input) {
        finishWords();
        const { type, namespace } = offered(request).find((tool) => tool.name === name)!;
        const call = { call_id: `call_${id}`, name, ...(namespace ? { namespace } : {}), status: "completed" };
        // A custom tool takes plain text, not JSON: the journey gives it as `input`.
        done(type === "custom" ? { ...call, type: "custom_tool_call", id: `ctc_${id}`, input: String(input.input) } : { ...call, type: "function_call", id: `fc_${id}`, arguments: JSON.stringify(input) });
      },
      end() {
        finishWords();
        const usage = { input_tokens: 100, input_tokens_details: { cached_tokens: 70 }, output_tokens: 20, output_tokens_details: { reasoning_tokens: 0 }, total_tokens: 120 };
        send("response.completed", { response: { id: `resp_${id}`, object: "response", status: "completed", model: request.model, output, usage } });
        response.end();
      },
    };
  },

  failure: chatCompletions.failure,
};
