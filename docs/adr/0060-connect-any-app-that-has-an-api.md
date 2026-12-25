# ADR 0060: Connect any app that has an API

Status: accepted, 2026-12-25; built the same day. Builds on [ADR 0004](0004-agent-runtime-and-safety.md) (risk, taint, egress, unknown outcomes), [ADR 0012](0012-mcp-servers.md) (an organization's own plugins) and [ADR 0026](0026-always-allow-approval-rules.md) (Always allow).

## Context

A bot can only work in an app BotDesk has a plugin for, or one that has an MCP server. A shop, a booking system or a company's own software mostly has neither. Almost all of them have an API with a key.

## Decision

**An owner or admin connects an app by the address of its API, a key and, when there is one, a link to its documentation.** It becomes the organization's own plugin, `api-<short id>`, switched on for a bot in its Tools tab like any other.

**Four tools.** BotDesk can't know what a request to an unknown API does. The method says most of it, and the words of a change can make it stricter:

| Tool | Requests | Risk |
|---|---|---|
| `look_up` | none: finds the way in the API's own description (OpenAPI 3 or Swagger 2) | read |
| `read` | GET | read |
| `change` | POST, PUT, PATCH, and GET for an address that acts | external-send; destructive or spend when its words say so |
| `delete` | DELETE | destructive |

- `read` runs by itself, also after outside text: it can only reach the one place the organization chose (egress `fixed`, as in ADR 0055). It refuses an address that says it does something (`/orders/7/cancel`, `/orders/batch-delete`, `chat.postMessage`, `?action=delete_order`): some APIs change things on a GET. It goes by the first and last word of each step, and knows every word that makes a change a deletion (`/drop-user-7`, `/rm/7`). Where words mislead, the app's own description decides: `/products/drop-shoulder-tee` opens when it lists `GET /products/{handle}`. It doesn't open when that entry is worded as an action itself, or when what fills the `{…}` is one: `/products/delete`, `/items/7/charge` for `GET /items/{id}/{action}`. A word too many costs one question, because the bot then uses `change`.
- `change` asks before it runs, at Ask before acting. On Autonomous it runs by itself until the run has read outside text, on Full access always.
- A change that says it deletes something counts as `destructive`, and one that says it moves money as `spend` (`/refunds`, `/invoices/7/pay`, `/payment_intents/pi_1/confirm`). BotDesk looks for the words in four places:
  - the path;
  - a value whose name says what to do, like `action`, `method`, `op` or `operationName`, also inside it (`{"action": {"type": "delete"}}`) and in a list (`{"actions": ["delete"]}`);
  - the addresses in a batch (`{"requests": [{"method": "POST", "url": "/orders/7/refund"}]}`);
  - the fields a GraphQL mutation asks for (`orderDelete`, `refundCreate`), whatever its aliases, comments and fragments say. A mutation that can't be read, or is longer than 100,000 characters, counts as `destructive`.
- That risk decides the policy, stands on the card and in the audit log, and Autonomous asks for both. A call can only be riskier than its tool, never less (`risk_of` in the plugin SDK). Editing one on its card into a deletion records a deletion.
- The card shows the app's host, the path and everything that is sent.
- No request says it's really another one. Many servers read `_method=DELETE` or `X-HTTP-Method-Override` as the method, so a name like that is refused in the query, the form, the body and the headers of all three, whatever its value and however it's written (`.method`, `_method[]`).

**The address holds.** Every call stays under the address the admin gave: same scheme, host, port and path, also as servers read it that take `..;x` for `..`. https and public addresses only. Redirects aren't followed; a bot is told where one led within the app, and asks again itself.

**The key stays in its place.** It's sealed like every key, goes only to the API's own scheme, host and port, and nobody can read it back. If an answer repeats it, it's blanked before anyone sees or saves it. Changing the address to another place needs the key again, so an edit can't carry a key somewhere else. When another server sends BotDesk to the API while it looks for the documentation, the key stays behind.

**A yes is for one address and one key.** Each call keeps which ones it was decided for. When an admin changes either while a question waits, approving it does nothing and says why. Renaming the app doesn't matter.

**An app with a key is the organization's account**, which only owners and admins give a bot. An app without one can be switched on by any member, so when it gets its first key, every bot loses it.

**Everything the app says is outside text**, its description too, and is cleaned before it's kept: without the key, and without what a database can't hold. A few hundred packed bytes can unpack to gigabytes, so BotDesk asks for gzip, opens it a little at a time up to its limit, and opens nothing else. The description reaches a bot only as an answer of `look_up`, never as an instruction or a tool's description. What the admin wrote about the app does stand in the tools' descriptions.

**The truth about a change.** A 4xx answer, a connection that was never made or a request that couldn't be sent means nothing happened. A lost connection, a 5xx or a redirect after sending means nobody can tell: the run stops for a person, and the request isn't sent again. A 2xx means it was done, also when its answer can't be read (packed another way, or too large): the bot is told that.

**No "Always allow", and no earned trust.** One tool does whatever its path says, so a rule for it would cover everything the app can do. A rule for one kind of request (`POST /notes`) is possible later. It would need a way to keep payments, access and permissions out, and guessing that from a path isn't good enough. On Autonomous and Full access the bot's level decides, as for other apps.

## What to know before connecting one

The key is the organization's. A bot answers everyone who can talk to it, so they can all find out what that key can read. The dialog says so.

An address is no secret: every member sees it, and so do the bots and the audit log. An app that wants its key inside its address (Telegram's `/bot<token>`) shows it to all of them. The dialog says that too.

BotDesk goes by a change's method and by words it knows, in English, in the four places above. On Autonomous a bot therefore asks before the `delete` tool, before a change with such a word there, and before any change once it has read something from outside. It doesn't ask before:

- a deletion or a payment in other words or another language (`POST /orders/7/close`);
- one that is said anywhere else: a name in the body (`{"deleteSheet": {…}}`), SQL or another text of the app's own, a field inside a mutation's field (`mutation { orders { delete } }`), a saved GraphQL query sent by its number;
- any other change with consequences, like a cancellation or a mail to every customer.

For an app where that matters, keep the bot at Ask before acting. The dialog says so in short.

A GET that changes something and doesn't say so in its address runs without a person. Nothing in the request gives it away. A key that may only read is the safe choice for a bot that only looks things up, and the dialog says that too.

## Left out

- **One tool per operation.** Stripe has hundreds. A model chooses badly among so many, and each description would be outside text among the tools.
- **Reading the documentation with a model, to make tools from it.** Costs the owner's plan, and a wrong tool looks as sure as a right one.
- **Signing in (OAuth), a key per member, files up and down, webhooks from the app.** Later, when somebody needs them.
