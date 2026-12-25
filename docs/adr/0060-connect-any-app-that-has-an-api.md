# ADR 0060: Connect any app that has an API

Status: accepted, 2026-12-25; built the same day. Builds on [ADR 0004](0004-agent-runtime-and-safety.md) (risk, taint, egress, unknown outcomes), [ADR 0012](0012-mcp-servers.md) (an organization's own plugins) and [ADR 0026](0026-always-allow-approval-rules.md) (Always allow).

## Context

A bot can only work in an app BotDesk has a plugin for, or one that has an MCP server. A shop, a booking system or a company's own software mostly has neither. Almost all of them have an API with a key.

## Decision

**An owner or admin connects an app by the address of its API, a key and, when there is one, a link to its documentation.** It becomes the organization's own plugin, `api-<short id>`, switched on for a bot in its Tools tab like any other.

**Four tools, so the policy needs nothing new.** BotDesk can't know what a request to an unknown API does. The method says enough:

| Tool | Requests | Risk |
|---|---|---|
| `look_up` | none: finds the way in the API's own description (OpenAPI 3 or Swagger 2) | read |
| `read` | GET | read |
| `change` | POST, PUT, PATCH, and GET for an address that acts | external-send |
| `delete` | DELETE | destructive |

- `read` runs by itself, also after outside text: it can only reach the one place the organization chose (egress `fixed`, as in ADR 0055). It refuses an address that says it does something (`/orders/7/cancel`, `chat.postMessage`): some APIs change things on a GET.
- `change` asks before it runs. The card shows the path and everything that is sent.

**The address holds.** Every call stays under the address the admin gave: same scheme, host, port and path. https and public addresses only. Redirects aren't followed; a bot is told where one led within the app, and asks again itself.

**The key stays in its place.** It's sealed like every key, goes only to the API's own scheme, host and port, and nobody can read it back. If an answer repeats it, it's blanked before anyone sees or saves it. Changing the address to another place needs the key again, so an edit can't carry a key somewhere else.

**Everything the app says is outside text**, its description too. That one reaches a bot only as an answer of `look_up`, never as an instruction or a tool's description. What the admin wrote about the app does stand in the tools' descriptions.

**The truth about a change.** A 4xx answer means nothing happened. A lost connection, a 5xx or a redirect after sending means nobody can tell: the run stops for a person, and the request isn't sent again.

**No "Always allow", and no earned trust.** One tool does whatever its path says, so a rule for it would cover everything the app can do. A rule for one kind of request (`POST /notes`) is possible later. It would need a way to keep payments, access and permissions out, and guessing that from a path isn't good enough. On Autonomous and Full access the bot's level decides, as for other apps.

## What to know before connecting one

The key is the organization's. A bot answers everyone who can talk to it, so they can all find out what that key can read. The dialog says so.

A GET that changes something and doesn't say so in its address runs without a person. Nothing in the request gives it away. A key that may only read is the safe choice for a bot that only looks things up, and the dialog says that too.

## Left out

- **One tool per operation.** Stripe has hundreds. A model chooses badly among so many, and each description would be outside text among the tools.
- **Reading the documentation with a model, to make tools from it.** Costs the owner's plan, and a wrong tool looks as sure as a right one.
- **Signing in (OAuth), a key per member, files up and down, webhooks from the app.** Later, when somebody needs them.
