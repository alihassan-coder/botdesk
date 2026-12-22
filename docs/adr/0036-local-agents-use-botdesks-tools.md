# ADR 0036: Local agents use BotDesk's tools, through the desktop app

Status: accepted, 2026-12-22. Builds on [ADR 0033](0033-local-agents-on-the-desktop.md) (local agents), [ADR 0004](0004-agent-runtime-and-safety.md) (the tool pipeline, policy, approvals) and [ADR 0012](0012-mcp-servers.md) (MCP). Details: [local agents tools contract](../architecture/local-agents-tools-contract.md).

## Context

A bot can work through a member's own Claude Code, Codex or OpenCode (ADR 0033). Those agents are strong, but in BotDesk they only see the chat and a folder: not the bot's connected apps, its memories, its skills, its files or its teammates. So a member's best model is the least useful bot on the team.

All these agents speak MCP. The question is where the MCP server lives and how it knows who is calling.

## Decision

**The desktop app serves BotDesk's tools to the agent on `127.0.0.1`, for one turn, and relays every call to the server over the link it already has.**

- The app already runs a small local MCP server per turn, with a random port and a secret path, for Claude Code's permission questions. It now also lists the bot's tools and passes calls on.
- The server gets three routes under the desktop token: list a turn's tools, make a call, and withdraw one. A call goes through the same tool pipeline as any bot's call: arguments checked, risk classified, policy, approval, at most once, recorded, outside text marked.
- The agent never asks its own permission question for a BotDesk tool: BotDesk's policy already decides. Its own tools (commands, file edits) still ask, as before.
- The bot's context goes with the turn: the date, its memories, skills and teammates.
- The agent's own plan (Claude Code's to-do list, Codex's and ACP's plan) shows in the chat as BotDesk's plan.

## Why not

- **A public MCP endpoint on the server with a token per turn.** It needs a second kind of secret handed to a third-party program, sometimes on its command line or in its config. A call that waits for a person outlives the public server's request limit. The relay asks again every 25 seconds instead.
- **Writing BotDesk into the agent's own config file.** It would stay after the turn, in every project the member opens, and it changes files that aren't ours.
- **Giving the agent the members' app credentials.** Credentials never leave the server's vault (ADR 0010).

## Consequences

- One change gives every local agent every app BotDesk supports, now and later.
- A tool call costs the server one short request, and a person's approval costs a few.
- Old desktop apps keep working without the tools: the text about them comes with the tool list, which only new apps ask for.
- A tool call left half done (the server stopped in the middle) is told to the agent as "not known", not retried. The run doesn't stop for a person, because the agent is still working and can check.
