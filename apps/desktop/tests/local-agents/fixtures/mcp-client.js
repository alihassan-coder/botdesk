// The small MCP client the fake programs share: Streamable HTTP, one session, one request at a time,
// and the cancel notification a real client sends when it gives up on a call.
"use strict";

/** A connected client for the MCP server at `url`. */
async function connectMcp(url, clientName) {
  let sessionId;
  let lastId = 0;
  const post = (message, signal) =>
    fetch(url, {
      method: "POST",
      signal,
      headers: { "content-type": "application/json", accept: "application/json, text/event-stream", ...(sessionId ? { "mcp-session-id": sessionId } : {}) },
      body: JSON.stringify({ jsonrpc: "2.0", ...message }),
    });
  const request = async (method, params, { cancelAfterMs } = {}) => {
    const id = ++lastId;
    const gaveUp = new AbortController();
    let timer;
    if (cancelAfterMs !== undefined) {
      timer = setTimeout(() => {
        void post({ method: "notifications/cancelled", params: { requestId: id, reason: "gave up" } }).then(() => gaveUp.abort());
      }, cancelAfterMs);
    }
    try {
      const response = await post({ id, method, params }, gaveUp.signal);
      sessionId = response.headers.get("mcp-session-id") || sessionId;
      const text = await response.text();
      const lines = text.split("\n").filter((line) => line.startsWith("data:"));
      const message = JSON.parse((response.headers.get("content-type") || "").includes("text/event-stream") ? lines.at(-1).slice(5) : text);
      if (message.error) throw new Error(message.error.message);
      return message.result;
    } catch (error) {
      if (gaveUp.signal.aborted) return null;
      throw error;
    } finally {
      clearTimeout(timer);
    }
  };
  const init = await request("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: clientName, version: "1" } });
  await post({ method: "notifications/initialized" });
  return {
    init,
    tools: async () => (await request("tools/list", {})).tools,
    /** The call's result, or null when it was cancelled after `cancelAfterMs`. */
    call: (name, args, options) => request("tools/call", { name, arguments: args, _meta: { progressToken: `p-${name}` } }, options),
  };
}

/**
 * Makes the calls in FAKE_TOOL_CALLS ([{name, arguments, cancelAfterMs?}]) on BotDesk's tools server, as a
 * model would: a "Not done yet" is followed by botdesk_wait. `around` sends what the program itself says
 * about a call. Resolves to the last answer's text.
 */
async function useBotTools(url, clientName, record, around) {
  const client = await connectMcp(url, clientName);
  record({ botTools: await client.tools() });
  let text = "";
  const one = async (name, args, options) => {
    const finished = await around(name, args);
    const result = await client.call(name, args, options);
    text = result ? result.content[0].text : "cancelled";
    record({ toolCall: name, text, isError: result ? result.isError === true : true });
    finished(text, Boolean(result && !result.isError));
    return text;
  };
  for (const call of JSON.parse(process.env.FAKE_TOOL_CALLS || "[]")) {
    await one(call.name, call.arguments || {}, { cancelAfterMs: call.cancelAfterMs });
    for (let callId; (callId = text.startsWith("Not done yet") && text.match(/callId "([^"]+)"/)?.[1]); ) await one("botdesk_wait", { callId });
  }
  return text;
}

module.exports = { connectMcp, useBotTools };
