# Local agents tools contract (BotDesk's tools, context and plan in a local turn)

Status: **being built** (2026-12-22). Reasons: [ADR 0036](../adr/0036-local-agents-use-botdesks-tools.md). Extends the [local agents contract](local-agents-contract.md): everything there still holds. JSON is camelCase, routes are under `/api/v1`, errors are `{"detail": "<sentence>"}`. When building changes something here, mark it *Built:* in this file.

## The flow

```
turn T is working on Ali's PC (desktop token as before)
  app  GET  /desktop/turns/T/tools ─────────────► the bot's tools + a paragraph about them
  app  starts its local MCP server for T: http://127.0.0.1:<port>/mcp/<secret>
  app  starts the agent with that server, for this session only
  agent calls gmail__send_email ─► local MCP server
       ─► POST /desktop/turns/T/tool-calls?wait=25 {callId, name, arguments}
              server: tool pipeline → policy → ask → Approval (Ali sees it, phone too)
              ◄─ {status: "pending", waitingFor: "approval"}      (the app asks again, same callId)
       Ali approves → the next ask runs the tool, once ◄─ {status: "done", text, isError}
  agent reads the answer and goes on
```

## API for the desktop app (desktop token)

The rules of the turn routes hold: another desktop's turn is `404`, a turn that isn't `working` is `409`.

### `GET /desktop/turns/{id}/tools`

```jsonc
{
  "tools": [{
    "name": "gmail__send_email",       // the name models already get; ^[A-Za-z0-9_-]{1,64}$
    "title": "Send an email",
    "description": "…",
    "inputSchema": { "type": "object" }, // JSON Schema, as the model gets it
    "readOnly": false                    // the tool's own risk class is `read`
  }],
  "instructions": "You also have BotDesk's tools…"  // added to the turn's instructions by the app; "" with no tools
}
```

- The tools are the run's toolset now (`runtime.toolset.load`): bindings, connections, the requester's rules. Nothing is offered that the bot couldn't use with an API model.
- Up to 50 tools go as they are, unless the apps' are big ([ADR 0049](../adr/0049-on-demand-tools-by-size.md)). With more, the list holds the core tools, the most used, and two more: `find_tools {query}` (finds tools and returns their names, descriptions and input schemas) and `use_tool {name, arguments}` (calls one). They use `runtime.tool_search` like on-demand tools (ADR 0024).
- `read_skill {name, file?}` is there when the bot has skills (ADR 0025).
- `read_result {result, start?, find?}` reads on in a long answer that was cut; the note in that answer says how.
- `team__handoff` is there when the bot may hand off: see "Teammates".
- Left out: `update_plan` (the agent has its own plan, see "Plan"). *Built:* also the `browser__` tools when the worker is a separate process (`worker_mode=separate`): a bot's browser lives in the process that opened it.
- *Built:* `find_tools` and `read_skill` only look things up, so they have no approval, no tool line and no record. A call through `use_tool` is recorded as the tool it calls. `use_tool` also takes `arguments` written as JSON text.

### `POST /desktop/turns/{id}/tool-calls?wait=0..25`

```jsonc
// request
{ "callId": "…",        // ≤ 120, unique in the turn; the same id is the same call
  "name": "gmail__send_email",
  "arguments": { } }    // ≤ 200 KB as JSON
// answer
{ "status": "done" | "pending",
  "text": "…",          // what the agent reads, when done: exactly what a model would read
  "isError": false,     // the call failed, was refused or was denied
  "waitingFor": null }  // when pending: "approval" | "teammate" | "running"
```

- The call goes through `tool_pipeline.prepare` → `record` → `execute` with the run's effective level **now** and the run's taint **now**. *Built:* the tool call id is always `t:` + a hash of `callId`, so any `callId` fits.
- **auto:** it runs in this request and the answer is `done`. The request may take as long as the tool's own time limit, whatever `wait` says.
- **deny / wrong arguments / unknown tool:** `done` with `isError: true` and the pipeline's sentence.
- **ask:** an Approval with `local_turn_id` set, and `pending` after `wait` seconds without a decision. The first ask after the decision runs the tool. The policy is checked again first (`recheck_after_approval`).
- **Asked again while it runs** (the app lost the connection): `pending`, `waitingFor: "running"`. A call still `started` longer than its time limit answers `done` with `isError: true`: "It isn't known whether this was done. Check before you try again."
- An answer with outside text marks the run tainted, before the answer goes out.
- Events: `tool_started`, `tool_finished`, `approval_requested`, `approval_decided`, as for any bot. The reply keeps its tool lines.
- These approvals are for BotDesk's own tools, so they behave like any bot's: the usual people may decide them (one that asks only because the agent has read the computer is that computer's owner's alone, ADR 0042), **Edit** and **Always allow** work, and `ApprovalOut.desktop` is still set. Only the agent's own questions (tool `local.*`) stay approve or deny. Deciding one never resumes the run: it wakes the waiting call.
- When the turn ends, its open approvals expire, as before. A run that was stopped gets `409`.
- *Built:* a requester who has left the organization gets `409` too: the turn may finish, but uses no more tools. Nor does `turns/next` hand them a turn of that organization.
- *Built (ADR 0042):* once the agent has read something on the computer, a call that sends something out (risk `external-send`) or can reach any address (egress `open`) is decided as after outside text: it asks in Ask before acting and Autonomous. So does whoever its work reaches (`runs.has_read`): a teammate it hands a task to and the one that reads a teammate's answer, a bot its reply mentions, and the backup model that takes over. Neither marks a run as tainted.
- *Built:* a call that started and whose end nobody knows is told to the agent as such, and is kept as `unknown` when the turn ends: never `failed`, never run again.
- *Built:* when a turn fails and the backup model takes over, that model is told what the agent already did with these tools, so nothing is done twice.

### Files ([ADR 0057](../adr/0057-files-between-your-computer-and-the-chat.md))

`GET …/tools` also answers `"fileTools": {"tools": [...], "instructions": "...", "maxBytes": 4194304} | null`: `files__send {path, name?}` and `files__fetch {path, shared?}`, in the shape of `tools`. The app offers them with the rest, adds the paragraph to the instructions, and never passes them to `tool-calls`. Null when the bot has no Files.

- `POST /desktop/turns/{id}/files?callId=…&path=march.xlsx`, the file as the raw body (`application/octet-stream`). Answers like `tool-calls`; the same `callId` with the same bytes is the same call. 413 when it's too big. `path` is the name in the bot's folder: the app reads the agent's `path` in the working folder and checks what may leave (`file-tools.ts`).
- `POST /desktop/turns/{id}/files/fetch` with `{"path", "shared"}`: the file as `application/octet-stream`, whatever its type. A call that failed answers JSON like `tool-calls`, with `isError`. Each ask is a call of its own.

### The browser ([ADR 0058](../adr/0058-a-browser-on-your-own-computer.md), [ADR 0064](../adr/0064-what-a-page-wants-to-send-waits-for-a-person.md))

`GET …/tools` answers `"browserHolds": true` when someone switched it on for the bot (`bots.browser_on_computer`), the server's owner allows it (`BROWSER_ON_OWN_COMPUTERS`), and the app reported version 0.5.1 or newer. `browser`, which apps from before ADR 0064 look at, is always false. An app that finds Chrome, Edge, Brave or Chromium then offers its own `browser__` tools (`browser/tools.ts`) in place of the server's, and never passes them to `tool-calls`: the browser is on this computer. It asks `POST …/permissions` as for the agent's own tools, with `tool: "browser"`, a `kind` and an `input`. While one of these is missing, every question is answered `deny`, also in a turn that began before:

| `kind` | When | Risk |
|---|---|---|
| `site-read` | what's on the page; a link to the same site, or among a search engine's results; before a press, which sends nothing by itself | read |
| `site-open` | an address the agent wrote, a search, a link to another site | read, and asks after outside text unless a person gave the address |
| `site-type` | words go into the page: a field, or a whole form | write-external |
| `site-save` | keep a file the page gave | write-external |
| `site-final` | open an address or a link that sounds like it does something by being opened | destructive |
| `site-send` | **what the page wants to send for a press.** The browser holds it until this is answered; `allow` lets exactly that go, `deny` fails it | destructive |

`browse`, `browse-read`, `browse-use` and `browse-final`, from an app before ADR 0064, are always answered `deny`.

- `input` always has `site` (where it leads, or the site the page sends to), `action` (BotDesk's words) and `address`; besides, `text`, `link`, `filled` and, with `site-send`:
  - `sends`: 1 to 100 of `{"method", "address", "fields": [{"label", "value", "covered"?: "private" | "typed"}], "unread", "raw"?, "through": {"method", "path", "operation"} | null}`. A covered field comes without its value: a password, card or code (`private`), or what the person typed in the window (`typed`). Where only a part of a value is covered or shortened, the value says so in place: `[typed by the person]`, `[a card or account number ending in 1111]`, `[1,234 characters not shown]`. Who gets it, how much and what it is come first. `unread` says in BotDesk's words what can't be shown. `raw` (up to 4,000 characters) comes only when the fields don't add up to the whole body, byte for byte: it's the body as it is, and nobody can approve such a request (`400`), because nobody saw all of it. `through` is what a rule may cover; null when none may, and for all that's sent while a no is open on that site.
  - `pressed`, `where` and `the_page_asks`: the page's own words, on what was pressed, around it, and in its "Are you sure?". The approval gives them back as `pageWords`, never among BotDesk's lines.
  - `refused_before`: `"this"` when someone said no to just what the page wants to send, `"site"` when to something else on that site; left out otherwise. The approval gives it back as `refusedBefore`, and its card says it. No rule lets such a request through, and none can be made of it. `422` for anything else.
- `picture`, beside `input`: the window right before the press, a PNG in base64, at most 1.5 MB, with the first ask only. It isn't part of the question. `GET /approvals/{id}/picture` gives it to whoever may decide the approval.
- `link`: `"page"` or `"results"`, with a `site-read` that follows one or presses something. After 20 of them in a run without a question, each asks (ADR 0037).
- `filled`: `[{"label", "value"}]`, all fields of a form that's filled in, without private ones. `422` when it, `sends` or the page's words don't have their shape. An `input` over 18 KB isn't asked: the app says no itself.
- The server adds the `kind` to what's kept as asked. **A `requestId` stands for one question:** the same id with another tool or `input` is answered `deny`. The app makes each `callId` once: sent again, it gets the first one's answer.
- A `deny` by a person has their words in `message` ("Denied by Ali. They said: two, not twelve").
- With `allow`, the answer has `mayLeaveSite`: true when a person approved this very step, wrote the address, or nothing from outside was read; false when a rule or the level let it through after outside text. Then the app keeps the page on `site` and tells the agent where it wanted to go. An older server leaves it out, which counts as false.

Each marks the run tainted. A rule ("always allow") covers `site-open`, `site-read` and `site-type` on one site (`alwaysAllow.site`), or `site-send` to one address (`alwaysAllow.sends`: `POST shop.example.com/api/cart (op: read)`), for one bot on one computer. When several requests wait at once, each needs its rule. Files it downloads go to `from-the-web/`, which counts as outside text like `from-botdesk/`.

### `POST /desktop/turns/{id}/tool-calls/{callId}/withdraw`

`204`. The agent stopped waiting: an approval nobody answered expires at once. A call that is running or done stays as it is. Safe to repeat. *Built:* a `callId` may hold slashes (URL-encoded or not).

### Plan: a new turn event

```jsonc
{"type": "plan", "steps": [{"text": "Read the failing test", "status": "pending" | "in_progress" | "completed"}]}  // ≤ 30 steps, text ≤ 200
```

The whole plan each time. The server keeps it on the turn (`local_turns.plan`, JSON, nullable, a new migration), sends `plan_updated` like the `update_plan` tool does, and gives it to the run when the turn ends, so the reply keeps its checklist. A plan with no steps clears it. An old server answers `422` to an unknown event type: the app then stops sending plans to that server and sends the other events again.

## The bot's context

`LocalTurnOut.instructions` grows from the bot's instructions to what any bot is told, built from the same functions as `runtime/prompt.py`:

1. Who it is and where it is: the bot's name, that people read its final message in a BotDesk chat, the person's name.
2. Today's date, the time and the time zone.
3. The bot's instructions.
4. "Things you remember": the memories recalled for this message (the graph's `recall` has already run).
5. The chat's summary when there is one, marked as background.
6. The task line when a teammate handed it this work.

*Built:* the date comes last, and is written when the desktop takes the turn, so a turn that waited has the right time.

It stays under 60000 characters. The bot's own instructions are never cut.

## Teammates

`team__handoff {bot, task, context?}` creates the task and its child run as ADR 0014 does. The tool call then stays `pending` (`waitingFor: "teammate"`) until the task ends, and answers `done` with the result, wrapped as another bot's output. The parent run stays `waiting_desktop`; the child may run in the same chat meanwhile. Withdrawing the call doesn't cancel the task. The hop and handoff limits hold.

*Built:*

- Each handoff has a message of its own in the chat (from the bot, with the task's card), because the turn's reply is still being written. A handoff has no tool line and no `tool_*` events.
- Several handoffs may wait at once; each call answers with its own teammate's result. A task that failed, was stopped or timed out answers with `isError: true` and says which.
- When the turn's run ends (finished or stopped), its open tasks are cancelled and their runs stopped, as for any bot.
- A teammate that is itself a local agent on the same desktop needs a free place there: the app works on 2 turns at once.

## Desktop app

- **One local MCP server per turn** (`mcp-server.ts`, on one random port), with an address of its own, each with its own secret, for each thing it serves: `botdesk` is Claude Code's `permission` tool, and `botdesk_tools` is the turn's tools. `tools/list` gives the turn's tools, `tools/call` relays and waits. The Host check and the Origin check stay.
- **Each adapter** adds the server to its agent for this session only, never by changing the member's config files, and never with a secret on a command line.
- **No second question:** a call to BotDesk's own server is allowed at once by the adapter. BotDesk's server decides it.
- **No second line:** the adapter doesn't send `step` events for BotDesk's own tools. The server records them.
- **Waiting:** the app repeats a pending call with the same `callId` until it's done, the agent cancels it (`notifications/cancelled` or a dropped connection → withdraw), or the turn ends.
- **Old servers:** `404` on `/tools` means a server without this. The turn runs as before, without tools.
- **Plans:** Claude Code's to-do tools, Codex's plan notification and ACP's `plan` update become `plan` events.

*Built:* what the installed programs made us add.

- **A call never waits longer than its agent allows.** After the agent's limit below, the app answers in words ("Not done yet: … is waiting for a person to approve it in BotDesk. … call `botdesk_wait` with callId …"), and one extra tool, `botdesk_wait {callId}`, waits on. That early answer isn't a withdrawal: the app keeps asking the server meanwhile. Only a cancel, a connection that dropped before any answer and didn't come back within 10 s, or the end of the turn withdraws a call. Cancelling a `botdesk_wait` withdraws nothing.
- **The same call keeps its `callId`.** Agents make a call again on a new connection and under a new request id, or because the model tries again. So the same tool with the same arguments is the same call for as long as the agent doesn't have its answer, also after a withdrawal. Once it has the answer, or side by side with the first, it's a new call.
- **What the agent did comes first.** Before each question and each ask about a call, the app sends the events that wait. If they can't be sent, nothing is asked, so the server never judges a question without knowing what was read (ADR 0042).
- **Quiet calls.** Every 15 s a waiting call gets an SSE comment, and a `notifications/progress` when the agent sent a progress token. Claude Code ends an MCP call after 5 minutes without an answer or progress, and comments don't count, so its permission questions had the same problem. Its idle limit is now off too. The local server never closes a quiet connection: Node does after 5 seconds, about when a model makes its first call, and a real OpenCode turn lost a call to that.
- **Files named with `@`.** Claude Code puts a file that a prompt names with `@` in front of its model without a tool call, also in print mode, so chat text like `@.env` would be a read that BotDesk never hears of. The app sets `CLAUDE_CODE_DISABLE_FILE_MENTIONS=1`: Claude Code then opens it with a tool, like any other file. Before 2.1.299 there is no such switch, so there the app reports a `read` step at the start of the turn (ADR 0042).
- **Someone who left the chat or the organization** (`409` with the turn still going on): when a heartbeat is accepted and the same ask is refused again at once, the agent gets the server's sentence and the turn goes on without that. At the start of a turn it runs without tools, and a `status` line says why. The turn is finished as usual.
- **A server that can't be reached** for 20 tries: the agent hears that it isn't known whether the call was done, and the app withdraws the question or call as soon as it can, so its approval card closes.
- **Known limit: OpenCode's commands can see the address of the bot's tools.** OpenCode 2 only takes these tools from its config, and `opencode acp` has no option for a config file: a file's path would have to be in its environment too (`OPENCODE_CONFIG`), and its shell tool gives a command its whole environment. So a program that OpenCode runs could call the bot's tools during that turn. It can't do more than the agent itself: BotDesk's server decides every call, risky ones ask a person, and the address dies with the turn. Claude Code gets a temp file, Codex its stdin.
- **Tools that can't be loaded** (the server keeps failing for three tries): the turn runs without them and a `status` line says so.
- **A plan for a server that answers `422`** becomes a `status` line with its current step, as before plans.

| Agent | How it gets `botdesk_tools` | A call waits |
|---|---|---|
| Claude Code | The temp `--mcp-config` file, with `alwaysLoad` and `timeout` = a day; `--allowedTools mcp__botdesk_tools` | 4 min |
| Codex | `config: {"mcp_servers.botdesk_tools": {url, default_tools_approval_mode: "approve", tool_timeout_sec: 86400}}` on `thread/start` and `thread/resume`, with `features.code_mode.direct_only_tool_namespaces: ["mcp__botdesk_tools"]`: called from its model's JavaScript, a tool that waits is left behind after 30 s. Only from 0.142 on: an older Codex refuses a thread with that name | 4 min |
| OpenCode 2 | `OPENCODE_CONFIG_CONTENT`: `mcp.servers.botdesk_tools` with `codemode: false`, and `"botdesk_tools_*": "allow"`. Through ACP the tools would only be reachable from Code Mode | 4 min |
| OpenCode 1 | `mcpServers` in `session/new` and `session/load`, with the same permission | 4 min |
| Antigravity | `mcpServers` in `session/new` and `session/load`; the app answers its question for these tools | 2 min |
| Copilot CLI | The same as Antigravity | 20 s |

- An ACP agent that doesn't advertise `mcpCapabilities.http` runs without the tools and a `status` line says so.
- **Answering an ACP agent's question for it** needs the tool call's title to be exactly one of the turn's tools (`botdesk_tools_<name>` and the like) and its kind to be `other` or absent, because some agents let the model write a command's title. Anything else goes to BotDesk's policy as before.
- **Fresh instructions in a continued session.** Claude Code keeps a session's first system prompt, so it also gets `--system-prompt-snapshot off` (from 2.1.257 on). Codex keeps the first `developerInstructions` until it compacts, so on `thread/resume` the current ones also come with the prompt. ACP agents always get them with the prompt.
- **OpenCode's Code Mode is off** (`"execute": "deny"`): it can fetch from the web without a question.
- **Claude Code's to-do tools** are asked for (`CLAUDE_CODE_ENABLE_TODO_TOOLS=1`), and as `TodoWrite` (`CLAUDE_CODE_ENABLE_TASKS=0`), which sends the whole list each time.

## Waiting and resuming (ADR 0040)

Built. Server: `services/local_turn_waits.py` (the rules), `local_turn_record.py` (what was done), `local_turn_core.py` (clock, waits, locks).

### Turn states

Open (`OPEN_TURN_STATES`; the run stays `waiting_desktop`): `queued`, `working`, and three that wait. Ended: `succeeded`, `failed`, `cancelled`, `expired`.

| State | `waitingReason` | Goes on |
| --- | --- | --- |
| `queued` | null, or `offline` once nobody took it for 5 minutes | when its desktop asks |
| `waiting_limit` | `limit` | by itself, when the limit has reset |
| `waiting_limit` | `ask` | when its requester says so |
| `interrupted` | `lost` | when its desktop is heard from |
| `parked` | `approval`, `teammate`, or `call` (BotDesk makes a call that was approved) | when the answer is there |

A waiting turn is a row in the database: no worker, connection or job is held. The minute's cron (`expire_local_turns`) and whoever decides something move it on.

### App → server

- `GET /desktop/turns/next?wait=N&running=a,b`: `running` holds the ids of the turns the app has an agent for (empty when none). It tells the server two things: this app understands a turn it's handed again, and a turn of this desktop that isn't in the list has lost its agent. **An app that sends no `running`** (0.2.1 and older) gets each turn once and is never parked; lost contact fails its turn, as before.
- A `session` event, as soon as the agent has one: `{"type": "session", "id": "…"}`. Only then can the turn go on after its agent has ended.
- `{"type": "parked"}`, the last event of an agent that ended because it only waited (below). No `finish`.
- `TurnFinish.limit`: `{"resetsAt": "2026-12-22T14:00:00Z" | null, "name": "session" | "weekly" | "plan"} | null`, only with `status: "failed"`. The app sends it only once every event before it was delivered, so nothing the agent did is missing from the record. From an app that sends no `running` the turn fails, as before.
  - Claude Code: a `rate_limit_event` whose `rate_limit_info.status` is `rejected` (`resetsAt`, Unix seconds). With `errorCode: "credits_required"` it isn't a wait: it fails with that sentence. Nor with `isUsingOverage`, where paid usage goes on.
  - Codex: a turn error with `codexErrorInfo: "usageLimitExceeded"`, and the reset time from `account/rateLimits/read` (the window at 100 percent, the later one when both are).
- Any call about an `interrupted` turn makes it `working` again: the same agent still works on it.

### Server → app

- A turn from `next` has `continues: true` when it was worked on before. `resumeSessionId` is then its own session, `prompt` says to carry on and holds the record (below), and `maxSeconds` is what's left of its working time (at least a minute). If the session is gone, the app doesn't start a fresh one: it finishes the turn as failed and says so.
- `park: true` in an answer that is still pending (`permissions`, `tool-calls`), after 5 minutes (`local_turn_park_seconds`), when the turn has a session and its app sends `running`. The app ends the agent when it does nothing but wait, and sends `parked`; until then it keeps asking.

### The plan's limit

- With a backup model the backup takes the step at once, as for any failed turn. Otherwise the turn waits until the reset time plus one minute.
- **Reset time unknown** (none sent, or more than 8 days away): `resumeAt` is null in the view, and it tries every hour, for 24 hours.
- **Told again within a minute of work** that the limit is reached: the same wait goes on. It isn't a new window, and isn't counted. When the reset it names has already passed, the next try comes after 5 minutes, then 15, then every hour.
- **Asks first** at the third window (`limitsUsed`), and at each one after it: `waitingReason: "ask"`. No answer within `approval_expiry_hours` fails the turn.
- Without a session, a turn that may have changed something isn't started again: it fails and says so.

### The computer is away

- **Nobody took it** for 5 minutes (`local_turn_wait_seconds`): the backup model takes it. Without one it waits as `offline` for 24 hours (`local_turn_offline_hours`), then expires.
- **Contact lost** (2 minutes, `local_turn_lost_seconds`): `interrupted`. After 5 minutes the backup takes over, unless the turn may have changed something; after 24 hours it fails. Whoever goes on then, whichever way, counts as having read the computer.
- **The agent is gone** (the app was closed, the computer restarted): its app's next `next` gets the turn again, to go on in its session.
  - If the app was never heard from since it took the turn, no agent had started: it's handed out as new.
  - Heard from, but without a session: the last steps may never have reached the server, so it isn't started again. It fails and says to check.
  - A call of the turn that is being made at that moment is waited for first. One whose maker died (still going after 15 minutes) is recorded as `unknown`.
  - After 8 cut-offs it fails.

### A person or a teammate takes long

- The app ended the agent and sent `parked`. A decision, a teammate's answer, or a question that expired puts the turn back in the queue. If the answer came while the agent was ending, it goes back at once.
- An approved call to a BotDesk tool is made by the server, without an agent (job `settle_local_turn`; the cron makes up for a lost job), once. The same goes for a turn that waits for its limit, and for one whose computer is quiet: its agent, back at that very moment, gets the answer and makes nothing again. The policy is checked again first.

### Nothing twice

- **The record in the prompt of a turn that goes on:** each call to BotDesk's tools whose answer the agent may not have, with its outcome (done and its result, failed, not allowed, not known), and each question of its own that a person answered meanwhile. The agent's own steps are in its session.
- **The same call again:** a call that isn't a read, with the same tool and arguments as one made before the agent was ended, is answered from the record once, and says it wasn't made again. Asked for once more, it's a new call.
- **A question answered while the agent was away** is answered from the record when the agent asks it again: a person isn't asked twice.
- Taint (`Run.tainted`) and `has_read` are the run's and the turn's, so they outlast every wait. A turn whose agent was cut off counts as having read the computer.
- Another agent, or a backup model, that takes over is told what was done, and which approved calls BotDesk still makes.

### Its requester leaves

- Whoever leaves a chat, or the organization, takes their computer and plan with them: their open turns there stop at once (`RunManager.requester_left`), without a backup model. The run fails with a sentence the chat shows.
- A stop that was missed does nothing more for them: `next`, the agent's calls and questions, a new turn, and an approved call all check that the requester is still in the chat. The minute's cron then stops the turn.
- A run on an API model goes on: it's the chat's. Only one that waits for an approval nobody left in the chat may give is stopped.

### The clock

`local_turn_max_seconds` counts working time over all of a turn's stretches (`worked_seconds`). Waiting for a person, a teammate, a limit or a computer doesn't count.

### Its requester's part

Only the requester (403 for others), and only while the turn waits (409 otherwise):

- `POST /orgs/{orgId}/runs/{runId}/local-turn/carry-on`: one more window. It goes on at the reset, or now when that has passed or isn't known.
- `POST /orgs/{orgId}/runs/{runId}/local-turn/switch {modelId}`:
  - the same local agent with another model goes on in its session;
  - another local agent starts anew with the whole chat and a list of what was done (400 when none of their computers has it ready);
  - an API model does the rest of the run, and gets the same list (400 when no key reaches it).
- Stop (`POST …/cancel`) works in every state.

### New messages

- `claim_run` doesn't start a run while another run of the same bot in the same chat is `waiting_desktop`. The chat's other bots don't wait for it.
- When the turn is over, each person's newest message starts a run that answers all they wrote meanwhile (up to 20). The other runs end `cancelled` with `taken_by_run_id`, and `message_read` is sent for their messages, as with "send now". Kept apart: slash commands, what was written before a `/new`, and what no person wrote (routines, triggers, tasks, other bots).
- "Send now" can't reach a local agent in the middle of a turn, so the web doesn't offer it then.
- A routine's slot is skipped while its last run is still open.

### Views

- `LocalTurnView` gains `waitingReason`, `waitingSince`, `resumeAt` (null when nobody said when the limit resets), `limitsUsed`, `requesterId` and `plan`. `local_turn_updated` is sent on each change.
- A reply that waited for a limit or a computer has a part `{"type": "waited", "waits": [{"reason": "limit" | "offline" | "lost", "agent", "agentName", "desktopName"}], "seconds", "requesterId"}`.

### Desktop app

- Claude Code that is quiet for 30 seconds after its answer, or after it was stopped, without a tool call open, is ended with everything it started. Its answer counts.
- A turn that only waits (an approval, a teammate) doesn't use one of the two working places. At most 6 processes in all.
- `powerSaveBlocker.start("prevent-app-suspension")` while at least one turn works, and stop after.
- After sleep (`powerMonitor` `resume`): report the agents, send a heartbeat for each running turn at once, and ask for the next turn.

*Built:*

- **Only waiting** means: the agent stands still for a question or a call that waits for a person or a teammate, and none of its own steps is running. A turn that goes on after a wait may briefly be a third one at work: its answer isn't held back for a place.
- **`409` on a question or a tool call** no longer ends the turn by itself: the app first sends a heartbeat. An `interrupted` turn is `working` again after it, and the app asks again with the same id; a turn that's over answers the heartbeat with `409`, and the agent stops.
- **The turn's time limit counts only working time:** neither time asleep nor time that only waits, as on the server. An agent may let one question or call wait up to a day.
- **An agent that's being parked, or ended because the app closes, gets no answer** to a question or call it waits for. A made-up "stopped" would stand in its session as the real answer.
- **A session is only sent when the agent can continue it:** an ACP agent without `loadSession` sends none, so it's never parked.
- **Claude Code waits for the prompt of a continued session.** The app switches `CLAUDE_CODE_RESUME_INTERRUPTED_TURN` off for its process: with it, Claude Code goes on with what it was cut off in before it reads the record.
- **A Claude Code sub-agent's question** counts as work, because the step that started the sub-agent is still running: such a turn keeps its place and isn't parked.
- **`limit.name`** is `session`, `weekly` or `plan` (the agent didn't say which). Codex's comes from the full window's length: up to a day is `session`. ACP agents have no way to say it, so their limits stay failures.
- **An older server** ignores `running`, and answers `422` to a `session` event: the app sends the rest again without it, and no more sessions in that turn (the next one tries again: the server may have been updated). A finish refused with `422` because of its `limit` is sent again without it.
- **Quitting the app** with a server that hasn't accepted this turn's `session` event finishes the turn as failed ("The BotDesk app was closed on this computer."), as in ADR 0033.

### Web

- In the chat, instead of the working line:
  - `limit`: "Your Claude limit resets at 14:00. @writer continues then."
  - `offline`: "Waiting for Ali's PC. @writer starts when it's back."
  - `lost`: "Ali's PC went quiet. @writer carries on when it's back."
  - `approval`: "Waiting for your answer." with a link to the card; `teammate`: "Waiting for @researcher."
  - `ask`: "This has used your Claude limit 3 times. Carry on when it resets at 19:00?" with **Carry on** and **Stop**.
  - Buttons otherwise: **Use another model** and **Stop**.
  - Messages written meanwhile show "@writer reads this when it's done".
- Times are in the reader's own time zone.
