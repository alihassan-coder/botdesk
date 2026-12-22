/*
 * The bot's own tools (its connected apps, skills, teammates…) as an endpoint of the turn's MCP server
 * (ADR 0036). They run on the BotDesk server, which decides what needs approval; the agent only sees
 * tools. A call can wait for a person longer than an agent lets one call take, so after `holdMs` the
 * agent gets a "not done yet" with the call's id, and `botdesk_wait` waits on. The call itself goes on
 * meanwhile: only the agent calling it off, or the turn ending, withdraws it.
 *
 * The server does each call id at most once, so a call made again must keep its id. Agents make one again
 * on a new connection and under a new request id, or because the model tries again. So the same tool with
 * the same arguments is the same call for as long as the agent doesn't have its answer.
 */
import { randomBytes } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { DROPPED, type McpAnswer, type McpEndpoint, type McpTool } from "./mcp-server";
import type { BotTool, BotToolCall, BotToolResult, WaitingFor } from "./types";

/** What agents call this MCP server; their names for its tools start with it. */
export const TOOLS_SERVER = "botdesk_tools";
export const WAIT_TOOL = "botdesk_wait";
/** Long enough for most approvals, short enough for the model's prompt cache to still be warm. */
export const HOLD_MS = 240_000;
/** How long a call whose connection went away waits for the agent to make it again, before it's withdrawn. */
const DROPPED_MS = 10_000;

/** A turn's tools, as the runner gives them to an adapter. */
export interface TurnTools {
  list: BotTool[];
  /** A paragraph about them, for the agent's instructions. */
  instructions: string;
  /** Asks the server until the call is done. Never rejects: what went wrong is in the answer. */
  call(call: BotToolCall, watch: { withdrawn: AbortSignal; waiting(what: WaitingFor): void }): Promise<BotToolResult>;
  /** The agent stands still for this call from now on, or no longer does. */
  hold(callId: string, on: boolean): void;
}

interface Call {
  id: string;
  name: string;
  args: Record<string, unknown>;
  waitingFor: WaitingFor;
  result: Promise<BotToolResult>;
  withdraw: AbortController;
  /** How many requests of the agent wait for it now. */
  holders: number;
  /** The agent has its result: the same call again is a new one. */
  answered: boolean;
  /** Its connection went away: withdraws it when the agent doesn't come back. */
  dropped: NodeJS.Timeout | undefined;
}

export function toolsEndpoint(tools: TurnTools, { holdMs = HOLD_MS, droppedMs = DROPPED_MS } = {}): McpEndpoint {
  const names = new Set(tools.list.map((tool) => tool.name));
  const calls = new Map<string, Call>();
  const requests = new Map<string, Call>();

  /** Asks BotDesk about the call, for the first time or again after it was withdrawn. */
  function ask(call: Call): void {
    call.withdraw = new AbortController();
    call.result = tools.call({ callId: call.id, name: call.name, arguments: call.args }, { withdrawn: call.withdraw.signal, waiting: (what) => (call.waitingFor = what) });
  }

  /** The call's answer, or "not done yet" once it has waited `holdMs`. */
  async function hold(call: Call, cancelled: AbortSignal): Promise<McpAnswer> {
    clearTimeout(call.dropped);
    if (++call.holders === 1) tools.hold(call.id, true);
    let timer: NodeJS.Timeout | undefined;
    const tooLong = new Promise<null>((resolve) => {
      timer = setTimeout(() => resolve(null), holdMs);
    });
    const gone = new Promise<McpAnswer>((resolve) => cancelled.addEventListener("abort", () => resolve({ text: "The call was cancelled.", isError: true }), { once: true }));
    try {
      const result = await Promise.race([call.result, tooLong, gone]);
      if (result && !cancelled.aborted) call.answered = true;
      return result ?? { text: notDoneYet(call) };
    } finally {
      clearTimeout(timer);
      if (--call.holders === 0) tools.hold(call.id, false);
    }
  }

  /** The call this one repeats: the same request sent again, or the same words while nobody has the answer. */
  function repeated(name: string, args: Record<string, unknown>, request: string): Call | undefined {
    const same = (call: Call) => call.name === name && isDeepStrictEqual(call.args, args);
    const resent = request ? requests.get(request) : undefined;
    return resent && same(resent) ? resent : [...calls.values()].find((call) => !call.answered && call.holders === 0 && same(call));
  }

  function start(name: string, args: Record<string, unknown>, cancelled: AbortSignal, request: string): Promise<McpAnswer> {
    let call = repeated(name, args, request);
    if (!call) {
      call = { id: `call_${randomBytes(6).toString("hex")}`, name, args, waitingFor: "running", result: Promise.resolve({ text: "", isError: true }), withdraw: new AbortController(), holders: 0, answered: false, dropped: undefined };
      calls.set(call.id, call);
      ask(call);
    } else if (call.withdraw.signal.aborted) ask(call);
    if (request) requests.set(request, call);
    const made = call;
    // Called off before its first answer: nobody will read the result, so nobody should have to approve it.
    cancelled.addEventListener(
      "abort",
      () => {
        if (cancelled.reason !== DROPPED) return made.withdraw.abort();
        clearTimeout(made.dropped);
        made.dropped = setTimeout(() => made.withdraw.abort(), droppedMs);
        made.dropped.unref();
      },
      { once: true },
    );
    return hold(made, cancelled);
  }

  return {
    tools: [...tools.list.map(asMcpTool), WAIT],
    call(name, args, cancelled, request) {
      if (name === WAIT_TOOL) {
        const id = isObject(args) && typeof args.callId === "string" ? args.callId.trim() : "";
        const call = calls.get(id);
        if (call) return hold(call, cancelled);
        return Promise.resolve({ text: `There's no call "${id.slice(0, 60)}" in this turn. Use the callId a BotDesk tool gave you.`, isError: true });
      }
      return names.has(name) ? start(name, isObject(args) ? args : {}, cancelled, request) : null;
    },
  };
}

/** Whether what an agent calls a tool (`botdesk_tools_gmail__send_email`, `mcp__botdesk_tools__…`) is one of these tools, and nothing else. */
export function isBotToolName(text: string, list: BotTool[]): boolean {
  const match = text.trim().match(NAME_IN_AGENT);
  return match !== null && (match[1] === WAIT_TOOL || list.some((tool) => tool.name === match[1]));
}
const NAME_IN_AGENT = new RegExp(`^(?:mcp__)?${TOOLS_SERVER}(?:__|: |[_\\-./:])([A-Za-z0-9_-]+)$`);

/** The bot's instructions, with the paragraph about its tools when the agent has them. */
export function withToolInstructions(instructions: string, tools: TurnTools | null): string {
  return [instructions.trim(), tools?.instructions.trim() ?? ""].filter(Boolean).join("\n\n");
}

const WAIT: McpTool = {
  name: WAIT_TOOL,
  title: "Wait for a BotDesk tool call",
  description:
    "Waits for a BotDesk tool call that answered \"Not done yet\", and returns its result. Do any other work you can first. If it still isn't done, it says so: call it again.",
  inputSchema: { type: "object", properties: { callId: { type: "string", description: "The callId from the \"Not done yet\" answer." } }, required: ["callId"] },
  annotations: { readOnlyHint: true },
};

function asMcpTool(tool: BotTool): McpTool {
  return {
    name: tool.name,
    ...(tool.title ? { title: tool.title } : {}),
    description: tool.description,
    inputSchema: tool.inputSchema,
    annotations: { ...(tool.title ? { title: tool.title } : {}), readOnlyHint: tool.readOnly },
  };
}

const WHY: Record<WaitingFor, string> = {
  approval: "is waiting for a person to approve it in BotDesk. It hasn't happened",
  teammate: "is waiting for a teammate to finish the work",
  running: "is still running",
};

function notDoneYet({ id, name, waitingFor }: Call): string {
  return `Not done yet: ${name} ${WHY[waitingFor]}. Do other work first if you can, then call ${WAIT_TOOL} with callId "${id}" for the result, before your final reply. Don't call ${name} again for the same thing.`;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
