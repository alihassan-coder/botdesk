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
- Up to 40 tools go as they are. With more, the list holds the core tools, the most used, and two more: `find_tools {query}` (finds tools and returns their names, descriptions and input schemas) and `use_tool {name, arguments}` (calls one). They use `runtime.tool_search` like on-demand tools (ADR 0024).
- `read_skill {name, file?}` is there when the bot has skills (ADR 0025).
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
- **Someone who left the organization** (`409` with the turn still going on): when a heartbeat is accepted and the same ask is refused again at once, the agent gets the server's sentence and the turn goes on without that. At the start of a turn it runs without tools, and a `status` line says why. The turn is finished as usual.
- **A server that can't be reached** for 20 tries: the agent hears that it isn't known whether the call was done, and the app withdraws the question or call as soon as it can, so its approval card closes.
- **Known limit: OpenCode's commands can see the address of the bot's tools.** OpenCode 2 only takes these tools from its config, and `opencode acp` has no option for a config file: a file's path would have to be in its environment too (`OPENCODE_CONFIG`), and its shell tool gives a command its whole environment. So a program that OpenCode runs could call the bot's tools during that turn. It can't do more than the agent itself: BotDesk's server decides every call, risky ones ask a person, and the address dies with the turn. Claude Code gets a temp file, Codex its stdin.
- **Tools that can't be loaded** (the server keeps failing for three tries): the turn runs without them and a `status` line says so.
- **A plan for a server that answers `422`** becomes a `status` line with its current step, as before plans.

| Agent | How it gets `botdesk_tools` | A call waits |
|---|---|---|
| Claude Code | The temp `--mcp-config` file, with `alwaysLoad` and `timeout` = a day; `--allowedTools mcp__botdesk_tools` | 4 min |
| Codex | `config: {"mcp_servers.botdesk_tools": {url, default_tools_approval_mode: "approve", tool_timeout_sec: 86400}}` on `thread/start` and `thread/resume` | 4 min |
| OpenCode 2 | `OPENCODE_CONFIG_CONTENT`: `mcp.servers.botdesk_tools` with `codemode: false`, and `"botdesk_tools_*": "allow"`. Through ACP the tools would only be reachable from Code Mode | 4 min |
| OpenCode 1 | `mcpServers` in `session/new` and `session/load`, with the same permission | 4 min |
| Antigravity | `mcpServers` in `session/new` and `session/load`; the app answers its question for these tools | 2 min |
| Copilot CLI | The same as Antigravity | 20 s |

- An ACP agent that doesn't advertise `mcpCapabilities.http` runs without the tools and a `status` line says so.
- **Answering an ACP agent's question for it** needs the tool call's title to be exactly one of the turn's tools (`botdesk_tools_<name>` and the like) and its kind to be `other` or absent, because some agents let the model write a command's title. Anything else goes to BotDesk's policy as before.
- **Fresh instructions in a continued session.** Claude Code keeps a session's first system prompt, so it also gets `--system-prompt-snapshot off` (from 2.1.257 on). Codex keeps the first `developerInstructions` until it compacts, so on `thread/resume` the current ones also come with the prompt. ACP agents always get them with the prompt.
- **OpenCode's Code Mode is off** (`"execute": "deny"`): it can fetch from the web without a question.
- **Claude Code's to-do tools** are asked for (`CLAUDE_CODE_ENABLE_TODO_TOOLS=1`), and as `TodoWrite` (`CLAUDE_CODE_ENABLE_TASKS=0`), which sends the whole list each time.

## Waiting and resuming (ADR 0040; built after the parts above)

### Turn states

`queued → working → succeeded | failed | cancelled`, and now also `working → waiting_limit → queued` and `working → interrupted → working | queued`. Both new states are open (`OPEN_TURN_STATES`), and the run stays `waiting_desktop`.

New columns on `local_turns` (same migration as `plan`, or another): `resume_at` (timestamptz, nullable), `waiting_reason` (String(20), nullable: `limit`, `offline`, `lost`), `attempts` (Integer, default 0, how often it was taken).

### App → server

- A `session` event, as soon as the agent has one: `{"type": "session", "id": "…"}`. The server keeps it as `agent_session_id`. *Built:* until the server hands a cut-off turn out again, it refuses this event (`422`), so the app still ends its turn when it closes.
- `TurnFinish` gains `limit: {"resetsAt": "2026-12-22T14:00:00Z" | null, "name": "session" | "weekly" | …} | null`, only with `status: "failed"`.
  - Claude Code: a `rate_limit_event` whose `rate_limit_info.status` is `rejected` (`resetsAt`, Unix seconds). With `errorCode: "credits_required"` it isn't a wait: it fails with that sentence. *Built:* nor with `isUsingOverage`, where paid usage goes on.
  - Codex: a turn error with `codexErrorInfo: "usageLimitExceeded"`, and the reset time from `account/rateLimits/read` (the window at 100 percent, the later one when both are).
- An app that comes back after losing contact sends `events` for its turn as before. If the turn is `interrupted`, that makes it `working` again and answers `{stop: false}`.

### Server

- **Finish with `limit`:** with a backup model, the backup takes the step (as any failed turn today). Otherwise the turn becomes `waiting_limit` with `resume_at` = the reset time plus one minute (or one hour from now when it isn't known, at most 8 tries). The minute's cron puts it back to `queued` when it's time: `resume_session_id` = its own session, and the prompt becomes "You stopped because your plan's limit was reached. It has reset. Look at what you already did, then carry on with the request." The reply so far and the plan stay.
- **Nobody took it** (`local_turn_wait_seconds`, 5 minutes): with a backup, as today. Without one it stays `queued` with `waiting_reason: "offline"` until `local_turn_offline_hours` (a new setting, 24), then expires as today.
- **Contact lost** (`local_turn_lost_seconds`): the turn becomes `interrupted` with `waiting_reason: "lost"`. The same desktop asking for its next turn gets it again, continuing its session. After `local_turn_offline_hours` it fails as today. With a backup model it goes to the backup after 5 minutes, unless it had already changed something.
- **The clock:** `local_turn_max_seconds` counts working time. Keep what was used so far (`worked_seconds`) and when the current stretch began; a pending approval, a `team__handoff` or `questions.ask` that waits, and both waiting states stop it. `overdue` uses it instead of `started_at`. Approvals of a local turn use `approval_expiry_hours`.
  - *Built:* waiting for an approval or a teammate. The server works it out from the approvals' and tasks' own times, so it needs no column of its own; `worked_seconds` comes with the two waiting states.
- **A long approval:** after 5 minutes of nothing but waiting for a person or a teammate, the server may ask the app to park the turn. `tool-calls` answers `{status: "pending", waitingFor: "approval" | "teammate", park: true}`, `permissions` answers `{decision: "pending", park: true}`. The app parks only when the server has accepted a `session` event and the agent does nothing but wait; otherwise it keeps asking, and may get `park: true` again. It ends the process, then sends `{"type": "parked"}` as the turn's last event, with no `finish`. The turn's state becomes `parked`, with `waiting_reason` `approval` or `teammate`. The decision puts it back to `queued`, and the resumed prompt says what was decided and, for a BotDesk tool, its result.
- **Taken again:** a turn from `next` has `continues: true` when this same turn was worked on before (limit, parked, lost contact). If its session is gone, the app doesn't start a fresh one: it finishes the turn as failed with a sentence that says so. Missing means false.
- **Closing the app:** when the server has accepted a `session` event, the app ends the agent and sends no `finish`; the turn becomes `interrupted` through lost contact and is taken again after the restart.
- **A turn still running** that `next` hands out again (the poll came before the heartbeat) isn't started twice: the app sends a heartbeat for the running one.
- **One turn per bot and chat:** `claim_run` doesn't start a run while another run of the same bot in the same chat is `waiting_desktop`. When that run ends, the newest queued one starts and answers all the messages since; the others are marked as read by it, as today for messages that arrive while a bot works.
  - *Built:* the first half. A run queued behind such a turn starts when the turn's run goes on, ends or is stopped, and doesn't hold up the chat's other bots meanwhile. Still to come: today each waiting message gets its own run, one after another, instead of one answer to all.
- **The record in a resumed prompt:** every BotDesk tool call of the turn with its outcome (`succeeded`, `failed`, `denied`, `unknown` for one that started and never finished), and a line that says not to repeat any of them without looking first.
- **Limits in a row:** `attempts` counts how often a limit put it back. At the third, it stays `waiting_limit` with `waiting_reason: "ask"` until the requester answers (`POST …/local-turn/carry-on`), or stops it.
- **`next` checks membership** of the organization again, as the tool routes do.
- **Never blindly:** a turn with no session that had a step other than a read, or a BotDesk tool call above `write-internal`, isn't started again. It fails with what it had done.
- **Use another model:** `POST /orgs/{orgId}/runs/{runId}/local-turn/switch {modelId}` by the requester. With another local agent the same turn goes back to `queued` with that agent, no session, and a prompt that lists the steps already done. With an API model the run goes on with it as its backup.
- **Views:** `LocalTurnView` gains `waitingReason` and `resumeAt`. `local_turn_updated` is sent on each change.
- **Routines:** a slot whose routine still has an open run is skipped, and the routine shows why.

### Desktop app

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
- **An older server** answers `422` to a `session` event: the app sends the rest again without it, and no more sessions in that turn (the next one tries again: the server may have been updated). A finish refused with `422` because of its `limit` is sent again without it.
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
