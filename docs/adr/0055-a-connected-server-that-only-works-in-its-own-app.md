# ADR 0055: A connected server that only works in its own app

Status: accepted, 2026-12-25; built the same day. Builds on [ADR 0004](0004-agent-runtime-and-safety.md) (taint and egress) and [ADR 0026](0026-always-allow-approval-rules.md). Changes [ADR 0012](0012-mcp-servers.md) §5: egress is no longer `open` for every MCP tool.

## Context

A tool that can open any address (`open`) could carry a secret out inside a URL. So once a run has read outside text, BotDesk treats every call to such a tool as sending something out, and a person has to approve it.

All MCP tools were `open`, and everything they return is outside text. In practice a bot connected to an issue tracker looked up one issue without asking, then asked for every other one. "Always allow" can't cover those calls (ADR 0026). Only Full access could, which takes away far more. People connected an app and got a bot that asks all day.

Most of these servers can't open other addresses. An issue tracker's server talks to the issue tracker.

## Decision

**An owner or admin can say, on the Review tools screen, that a server only works in its own app.** The switch is off for every server until someone turns it on.

- With it on, the server's tools have egress `fixed`, like BotDesk's own Gmail or `web.search`: requests always go to the one service the organization chose.
- So a tool marked "Reads your data" runs without asking, also after the bot has read outside text.
- Nothing else changes. Results are still outside text and still taint the run. Tools that send, change or delete keep their rules, and in a tainted run they still ask.
- The server's own claims never turn it on. The choice is in the audit log with the review it was saved in.
- A tool that changes on the server still waits for a new review before any bot can use it (ADR 0012 §4).

## What a wrong answer costs

If the switch is on for a server that does open other addresses, a page the bot read could make it send something out through a "read" tool, without a person seeing it. That is why the screen names the condition ("can't open other websites"), why it's per server, and why it's an admin's choice. The server itself sees the arguments either way.

## Left out

- **Working it out ourselves.** BotDesk sees the call to the server, not what the server does with it. The annotation `openWorldHint` says something close, but it's the server's own claim, and a server that wants to be trusted would set it.
- **Per tool instead of per server.** Finer, but a list of 40 switches gets the same answer 40 times. A server with one fetch tool can have that tool turned off.
