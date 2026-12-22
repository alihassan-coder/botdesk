/*
 * Claude Code's permission prompt tool (`--permission-prompt-tool mcp__botdesk__permission`), as an
 * endpoint of the turn's MCP server. Each question goes to BotDesk's server, which decides it with the
 * bot's security level, and the answer goes back. It holds until the decision: Claude Code needs one.
 */
import type { McpEndpoint } from "./mcp-server";

/** What Claude Code sends to the permission tool. */
export interface PermissionRequest {
  tool_name: string;
  input: Record<string, unknown>;
  tool_use_id?: string;
}

/** What the tool answers, as JSON text (the Agent SDK's PermissionResult shape). */
export type PermissionResult = { behavior: "allow"; updatedInput: Record<string, unknown> } | { behavior: "deny"; message: string };

/** The MCP server's name in Claude Code. The bot's tools are another one, so allowing those never covers this. */
export const PERMISSION_SERVER = "botdesk";
export const PERMISSION_TOOL = "permission";

/** `decide`'s signal aborts when the caller hangs up before the answer (it stopped waiting). */
export function permissionEndpoint(decide: (request: PermissionRequest, withdrawn: AbortSignal) => Promise<PermissionResult>): McpEndpoint {
  return {
    tools: [
      {
        name: PERMISSION_TOOL,
        description: "Asks BotDesk whether a tool call may run. BotDesk decides with the bot's security level, or asks a person.",
        inputSchema: {
          type: "object",
          properties: {
            tool_name: { type: "string", description: "The tool that wants to run." },
            input: { type: "object", description: "The tool's input." },
            tool_use_id: { type: "string" },
          },
          required: ["tool_name", "input"],
        },
      },
    ],
    call(name, args, withdrawn) {
      const request = name === PERMISSION_TOOL ? parsePermissionRequest(args) : null;
      if (!request) return null;
      return decide(request, withdrawn)
        .catch((): PermissionResult => ({ behavior: "deny", message: "The turn was stopped." }))
        .then((result) => ({ text: JSON.stringify(result) }));
    },
  };
}

function parsePermissionRequest(args: unknown): PermissionRequest | null {
  if (typeof args !== "object" || args === null) return null;
  const { tool_name, input, tool_use_id } = args as Record<string, unknown>;
  if (typeof tool_name !== "string" || !tool_name || tool_name.length > 200) return null;
  const toolInput = typeof input === "object" && input !== null && !Array.isArray(input) ? (input as Record<string, unknown>) : {};
  return { tool_name, input: toolInput, ...(typeof tool_use_id === "string" ? { tool_use_id } : {}) };
}
