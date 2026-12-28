# Local agents contract (desktops, local turns, `waiting_desktop`)

Status: **built** (server, desktop app and web), merged on 2026-12-18 (PR #11) and shipped in desktop 0.2.0; see "Built: server notes" below. Reasons: [ADR 0033](../adr/0033-local-agents-on-the-desktop.md). Related: [ADR 0004](../adr/0004-agent-runtime-and-safety.md) (policy, taint, approvals), [ADR 0031](../adr/0031-desktop-app.md) (the desktop app and its bridge), [handoffs contract](handoffs-contract.md) (how a run pauses and resumes), [connections contract](connections-api-contract.md) (a member's own things serve only their own runs). Terms: [GLOSSARY.md](../../GLOSSARY.md) (**Local agent**, **Desktop**, **Local turn**).

JSON is camelCase. Every route is under `/api/v1`. Errors are `{"detail": "<sentence people can read>"}`. When building changes something here, mark it *Built:* in this file.

## The flow in one picture

```
Ali (desktop app) ── Settings → Local agents → "Use this computer"
   web  POST /desktops ──────────────► server: desktop row + token (shown once)
   web  bridge.link({desktopId, token, apiOrigin}) ► app: token → safeStorage, runner starts
   app  detects tools ─ PUT /desktop/agents ───────► server: desktop.agents, lastSeenAt
   app  GET /desktop/turns/next?wait=25 (loop) ────► server (long poll)

Ali in chat: "@coder fix the failing test"        bot @coder, model desktop:claude-code/sonnet
   run R: load_context → recall → desktop_turn
          requester = Ali, Ali's desktop has claude-code ready and online
          → local turn T (queued) → interrupt → R is waiting_desktop, worker free
   app  takes T (working) → spawns `claude -p …` in ~/BotDesk/coder
   app  POST /desktop/turns/T/events  text/step ────► message_delta, tool_started/finished (SSE)
   Claude asks "run npm test?" → app POST /desktop/turns/T/permissions
          server: policy(level, risk=destructive) → ask → Approval A (Ali sees it, phone too)
          Ali approves → the app's waiting call returns allow → Claude runs it
   app  POST /desktop/turns/T/finish {reply, sessionId}
          → T succeeded → R resumes → save_reply → remember → R succeeded
```

## Ids and names

### Local agents

| Agent id | Name | Program | Protocol | Sign in (shown to people) |
|---|---|---|---|---|
| `claude-code` | Claude Code | `claude` | `claude -p`, stream-json out, permission prompt tool over a local MCP server | `claude` (then `/login`) |
| `codex` | Codex | `codex` | `codex app-server` (JSON-RPC over stdio, no `jsonrpc` field on the wire) | `codex login` |
| `opencode` | OpenCode | `opencode` | `opencode acp` (Agent Client Protocol v1) | `opencode auth login` (free models need none) |
| `antigravity` | Antigravity | `agy` (or `antigravity`) | `agy acp` (ACP) | `agy` |
| `copilot` | Copilot CLI | `copilot` | `copilot --acp --stdio` (ACP) | `copilot` then `/login` |

Agent status (one per agent per desktop): `ready` (installed and signed in, has models), `signed_out` (installed, needs sign-in), `not_installed`, `error` (installed but the check failed; `detail` says why).

### Model ids

A bot's `modelId` for a local agent is `desktop:<agent>/<model>`:

- `desktop:claude-code/sonnet`, `desktop:codex/gpt-6.1-sol`, `desktop:opencode/opencode/big-pickle`.
- Split at the first `/` after `desktop:`: agent `opencode`, model `opencode/big-pickle`.
- `model` is the agent's own model id. `default` means "the tool's own default".
- The model part matches `^[A-Za-z0-9._:/@+-]{1,120}$`. It already fits the bot's `MODEL_ID_PATTERN`.
- The provider id `desktop` is not a `ProviderKind` and has no adapter. It is parsed before provider lookup.
- `backupModelId` may **not** be a `desktop:` model: the backup is what runs when no desktop can.
- In model lists the provider is `desktop` and the name is `"<agent name> · <model name>"` (for example `Claude Code · Sonnet`). The web groups provider `desktop` as **On your computer**.

## Data model (one migration; `down_revision` = the head when you build, today `2d5a22ea81a3`)

### `desktops`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | FK `users`, cascade, indexed | The member whose computer it is. A desktop belongs to a person, not an org: it serves their runs in every org they're in. |
| `name` | String(60) | Shown to people ("Ali's PC"). The app sends the computer's name, and people can rename it. |
| `platform` | String(20) | `win32`, `darwin` or `linux`. |
| `app_version` | String(40) | |
| `token_hash` | String(64), unique | SHA-256 hex of the desktop token (`security.hash_token`). |
| `token_hint` | String(8) | Last 4 characters, to tell tokens apart. |
| `agents` | JSON, default `[]` | The last report, as `LocalAgentOut` items. |
| `always_on` | boolean, default false | *Built (2026-12-23):* linked with the `botdesk` command, on a computer that's always on ([ADR 0052](../adr/0052-bots-that-work-while-your-laptop-is-closed.md)). |
| `created_at`, `last_seen_at` | timestamptz | `last_seen_at` moves on every runner call. **Online** = seen in the last 90 s. |

At most 10 desktops per user (`409` beyond).

*Built (2026-12-23):* `desktop_link_codes` has at most one row per user: the hash of their open link code, and until when it works.

### `local_turns`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `org_id` | FK, cascade, indexed | |
| `run_id` | FK `runs`, cascade, indexed | *Built:* unique (`uq_local_turns_run_id`): one turn per run, the key that makes handing over safe to repeat. |
| `thread_id` | FK, cascade | |
| `bot_id` | FK `bots`, SET NULL, nullable | |
| `desktop_id` | FK `desktops`, SET NULL, nullable, indexed | The desktop it was handed to. |
| `requester_id` | FK `users`, SET NULL | Copied from the run; always the desktop's owner. |
| `agent` | String(40) | `claude-code`… |
| `model` | String(120) | The agent's model id. |
| `state` | String(20), default `queued` | `queued` → `working` → `succeeded` / `failed` / `cancelled`; `queued` → `expired` (never picked up) or `cancelled`. |
| `instructions` | Text | The bot's instructions when the turn was made. |
| `prompt` | Text | What the agent is asked (see "The prompt"). |
| `resume_session_id` | String(200), nullable | The agent session to continue (see "Sessions"). |
| `reply` | Text, nullable | Collected from `text` events; replaced by `finish.reply`. |
| `reply_message_id` | uuid (no FK) | *Built:* the id the run's reply message will have, chosen when the turn is made, so `message_delta` and the saved reply (or the backup's) share it. |
| `error` | String(2000), nullable | |
| `agent_session_id` | String(200), nullable | From `finish.sessionId`. |
| `detail` | String(200), nullable | Last `status` event ("Reading files…"). |
| `steps` | Integer, default 0 | Steps recorded as tool executions (cap 200). |
| `created_at`, `started_at`, `finished_at`, `last_event_at` | timestamptz | `last_event_at` moves on every events call, including empty heartbeats. |

### Changes to existing tables

- `runs.status` gains `waiting_desktop` (String(20) already fits; it joins `PAUSED_STATUSES`). Its meaning: a local turn is queued or working for this run.
- `approvals.local_turn_id`: FK `local_turns`, cascade, nullable, indexed. Set for a local agent's permission question. Such an approval still has its `tool_execution_id` (see "Permissions").
- *Built:* `runs.error_code` grows from String(20) to String(40), for `local_agent_unavailable`. The migration is `7c3e9a1f5d20`; going down cancels runs in `waiting_desktop` and deletes local approvals.

## API for people (session cookie)

| Route | Body | Answer |
|---|---|---|
| `POST /desktops` | `{name, platform, appVersion}` | `201 {desktop: DesktopOut, token}`: the token is in this answer only. |
| `GET /desktops` | | `{desktops: DesktopOut[]}`: the caller's own, newest first. |
| `PATCH /desktops/{id}` | `{name}` | `DesktopOut` |
| `DELETE /desktops/{id}` | | `204`. Fails its `working` turns ("Ali's PC was unlinked") and cancels `queued` ones. |

| `POST /desktops/link-code` | | *Built (2026-12-23):* `201 {code, expiresAt}`, for a computer that's always on. It works once, for 10 minutes; a new one, or a new password, ends it. `409` with 10 desktops. |

Only the owner sees or changes their desktops. Anyone else's id answers `404`.

**Linking with a code** (*built 2026-12-23*, ADR 0052). `POST /desktop/link {code, name, platform, appVersion}` has no session and no token, and answers as `POST /desktops` does. A wrong, a used and an expired code get the same `400`, and an address gets 10 tries a minute.

```jsonc
// DesktopOut
{
  "id": "uuid",
  "name": "Ali's PC",
  "platform": "win32",
  "appVersion": "0.2.0",
  "online": true,
  "lastSeenAt": "2026-12-18T10:00:00Z",   // null until the app first calls in
  "createdAt": "2026-12-18T09:58:00Z",
  "tokenHint": "x9Qa",
  "alwaysOn": false,                      // linked with the botdesk command (ADR 0052)
  "runsBrowser": true,                    // appVersion is new enough for a bot's browser there (ADR 0064)
  "agents": [LocalAgentOut]
}
// LocalAgentOut (the app reports these; the server stores and returns them)
{
  "id": "claude-code",                   // one of the five agent ids; unknown ids are dropped
  "name": "Claude Code",
  "version": "2.1.347",                  // null when not installed
  "status": "ready",                     // ready | signed_out | not_installed | error
  "detail": "Signed in with your Claude plan",   // ≤ 200 chars, or null
  "signInCommand": "claude",             // what to run in a terminal to sign in, or null
  "usesApiKey": false,                   // true: an API key in the environment bills instead of the plan
  "models": [{"id": "sonnet", "name": "Sonnet"}]  // ≤ 100; [] unless ready
}
```

**Model list.** `GET /orgs/{orgId}/models` adds, for the calling member only, every model of every `ready` agent on their desktops (online or not). Ids are `desktop:<agent>/<model>`, with no duplicates, provider `desktop` and no pricing. `GET /orgs/{orgId}/providers` adds `{id: "desktop", name: "On your computer", …}` when the member has a linked desktop. Follow the existing `ProviderOut` fields, with no key.

**Bots.** `require_usable_model` accepts `desktop:<agent>/<model>` for a known agent id whatever the desktops say today. Someone may choose it before linking, and other members may have the tool. A `desktop:` `backupModelId` answers `422`.

**Approvals.** `ApprovalOut` gains `desktop: {id, name, agent, agentName} | null` (set when `local_turn_id` is). Deciding one with `editedArgs` answers `400`. `remember` saves a rule for that command on that computer, when `alwaysAllow` offers one ([ADR 0056](../adr/0056-always-allow-on-your-own-computer.md)).

## API for the desktop app (desktop token)

Header: `Authorization: Bearer <desktop token>`.

- The token is `bdd_` followed by `secrets.token_urlsafe(32)`. It is shown once and stored hashed.
- It authenticates **only** the routes below, and it never works as a session: `current_user` must reject it.
- A wrong or deleted token answers `401` with a `detail`, and the app then forgets it. A `401` without one isn't BotDesk's (a proxy's sign-in page), and counts as offline.
- Every route moves `last_seen_at`.
- Rate limit: 600 calls a minute per desktop.

| Route | Body | Answer |
|---|---|---|
| `GET /desktop` | | `DesktopOut` (checks the link) |
| `DELETE /desktop` | | `204`: unlinks itself, as `DELETE /desktops/{id}` does (*built 2026-12-23*, `botdesk unlink`) |
| `PUT /desktop/agents` | `{appVersion, agents: LocalAgentOut[]}` (≤ 10 agents) | `DesktopOut` |
| `GET /desktop/turns/next?wait=0..25` | | `200 LocalTurnOut` or `204` |
| `POST /desktop/turns/{id}/events` | `{events: TurnEvent[]}` (≤ 200; `[]` is a heartbeat) | `{stop: boolean}` |
| `POST /desktop/turns/{id}/permissions?wait=0..25` | `PermissionAsk` | `PermissionAnswer` |
| `POST /desktop/turns/{id}/permissions/{requestId}/withdraw` | `{}`, or `{"why": "person-acted"}` when someone used the bot's browser window while its question waited (ADR 0064): the card says so | `204` *Built (2026-12-19):* the agent stopped waiting for that question (Claude Code's `notifications/cancelled` or a dropped call, Codex's `serverRequest/resolved`). A question nobody answered expires at once and `approval_decided` is sent, so nobody approves an action that won't run; asking it again answers deny. Decided, unknown or ended: nothing changes. Safe to repeat. |
| `POST /desktop/turns/{id}/finish` | `TurnFinish` | `204` |

Rules for the turn routes:

- A turn of another desktop answers `404`.
- A turn that is no longer `working` answers `409 {detail}`, and the app stops the agent.
- `events` answers `{stop: true}` when the run was stopped or the turn was cancelled. The app then cancels the agent and calls `finish` with `cancelled`.

**Taking a turn** (`next`):

- It returns the oldest `queued` turn for this desktop, sets it to `working` with `started_at`, and announces `local_turn_updated`.
- With nothing queued it waits up to `wait` seconds, waking on the event bus and checking again every 3 s, then answers `204`.
- It closes the request's database connection while waiting, as `follow_events` does.

```jsonc
// LocalTurnOut
{
  "id": "uuid",
  "runId": "uuid", "orgId": "uuid", "threadId": "uuid",
  "bot": {"id": "uuid", "name": "Coder", "handle": "coder"},
  "agent": "claude-code",
  "model": "sonnet",
  "instructions": "You fix bugs…",       // ≤ 60000 chars
  "prompt": "…",                         // ≤ 100000 chars, see "The prompt"
  "resumeSessionId": null,               // or the agent session to continue
  "securityLevel": "ask-before-acting",  // the run's effective level
  "maxSeconds": 3600,
  "createdAt": "…"
}
// TurnEvent: one of
{"type": "text", "text": "I found the bug in "}                    // reply text to append, ≤ 20000 chars
{"type": "step", "id": "toolu_01", "title": "Run npm test", "kind": "execute",
 "status": "running" | "succeeded" | "failed", "detail": "3 passed"}  // id ≤ 120, title ≤ 200, detail ≤ 2000
{"type": "status", "text": "Reading files…"}                         // ≤ 200 chars
// PermissionAsk
{"requestId": "…",          // ≤ 120, unique per turn; repeats are the same question
 "tool": "Bash",             // the agent's own tool name, ≤ 80
 "kind": "execute",          // read | edit | delete | move | search | execute | think | fetch | other
 "title": "Run a command",   // ≤ 200
 "summary": "npm install",   // ≤ 2000
 "input": { }}               // the tool's input, ≤ 20 KB as JSON
// PermissionAnswer
{"decision": "allow" | "deny" | "pending", "approvalId": "uuid" | null, "message": "Denied by Ali" | null}
// TurnFinish
{"status": "succeeded" | "failed" | "cancelled",
 "reply": "…",               // the final answer, ≤ 200000 chars ("" allowed when failed)
 "error": null,              // ≤ 2000, when failed
 "sessionId": null,          // the agent's session id, ≤ 200, to continue next time
 "usage": {"inputTokens": 0, "outputTokens": 0} | null}
```

`finish` can be called again safely. Once a turn has ended, a repeat answers `204` and changes nothing.

## How a run uses a local turn (server)

1. **Pick the desktop.** The run's model (the bot's `modelId`) is `desktop:<agent>/<model>`. The candidates are the **requester's** desktops whose report has that agent `ready`, newest `last_seen_at` first.
   - *Built (2026-12-23, ADR 0052):* first the one where this bot's last turn in this chat ran with this agent, if it's online. Then one that's always on and online, then any other that's online.
   - If none is online, the turn goes to the newest candidate and waits for it.
   - If there are no candidates (or no requester), there is no turn: run the bot's backup model as a normal model step. Without a backup, fail the run with `error_code` `local_agent_unavailable` and a sentence. For example: "@coder works through Claude Code on the computer of whoever asks, and Sara has no BotDesk desktop app with Claude Code ready. Set a backup model in the bot's settings to cover this."
2. **Hand it over.** Add a graph node (for example `desktop_turn`; never rename existing nodes). It runs where the model step would, when the effective model is a local agent.
   - It creates the turn: `queued`, idempotent per run step.
   - It announces `local_turn_updated`, then calls `interrupt({"localTurnId": id})`.
   - `_execute` tells this interrupt apart from `{"approvalId"}` and pauses the run as `waiting_desktop`. No job is left waiting.
3. **Stream.**
   - `text` events append to `local_turns.reply`. They are announced as `message_delta {messageId: <the run's reply message id>, botId, text}` through the token batcher.
   - `step` events create or update one `ToolExecution` per step `id`, with tool name `local.<agent>.<tool or kind>` and the risk of its kind. They are announced as `tool_started` and `tool_finished`. After 200 steps they are only announced.
   - `status` events set `detail` and announce `local_turn_updated`.
4. **End.**
   - `finish`, an expiry or a lost desktop ends the turn and resumes the run (`runs.resume`). The node returns the result: on success, `state["reply"]` is set and the graph goes on to `save_reply` and `remember` as usual.
   - On `failed` or `expired`: with a backup model, the node goes on as a normal model step with the backup. Without one, the run fails with the turn's error.
   - On `cancelled`, the run is cancelled.
   - Usage is saved per turn with provider `desktop`, the model id, the tokens, `cost_usd = 0` and `estimated = true`. The member's plan pays, so it never counts against a budget.
5. **Waiting limits** (settings, with these defaults):
   - `local_turn_wait_seconds = 300`: a `queued` turn not taken by then becomes `expired`. Its error is "Ali's PC didn't pick this up in 5 minutes. Is the BotDesk app open?"
   - `local_turn_lost_seconds = 120`: a `working` turn with no events call for that long becomes `failed` ("Lost contact with Ali's PC").
   - `local_turn_max_seconds = 3600`: sent as `maxSeconds`. The app stops the agent once it has worked for that long; waiting for an answer or a teammate doesn't count (ADR 0040).
   - A cron task every minute, like `expire_approvals`, applies these limits and resumes the runs.
6. **Stop.** Stopping a run in `waiting_desktop` cancels its turn at once. The run is cancelled, the app's next `events` call gets `{stop: true}`, and later calls get `409`.
7. **Recovery.**
   - `runs_to_pick_up` must not pick up a `waiting_desktop` run while its turn is `queued` or `working`.
   - It must pick it up when the turn has ended (a resume that got lost).
   - `take_turn` resumes a `waiting_desktop` run with `Command(resume=<turn result>)`.
8. **Live status for the web.** SSE kind `local_turn_updated`, data:
   `{runId, botId, turn: {id, state, desktopId, desktopName, agent, agentName, model, detail, startedAt}}`.
   It is sent when the turn is made, taken, gets a status or ends. *Built:* `startedAt` (ISO, null while queued) is
   added. The same turn object is on runs in `waiting_desktop` in `GET /orgs/{orgId}/threads/{threadId}/runs`
   (`runs[].localTurn`, null for other runs), so a chat opened mid-turn can show it. Pausing also sends
   `run_waiting_desktop {status: "waiting_desktop", localTurnId}`, and resuming sends `run_resumed {botId, after: "desktop"}`.

## Permissions (the agent asks, BotDesk's policy decides)

The kind becomes a **risk class**:

| Kind | Risk class |
|---|---|
| `read`, `search`, `think` | `read` |
| `fetch` | `read`, with egress `open` |
| `edit`, `move` | `write-external` |
| `delete`, `execute`, `other` | `destructive` |

`policy.decide(level, risk, tainted=run.tainted, egress)` gives:

- **auto:** answer `allow` at once. A decision trace is saved on a `ToolExecution` row, and no Approval is made.
- **deny:** answer `deny`, with message "Not allowed at <level>".
- **ask:** make a `ToolExecution` (status `waiting_approval`) and an `Approval` with `local_turn_id`.
  - Tool name: `local.<agent>.<tool>`, for example `local.claude-code.Bash`.
  - Title: the ask's `title`.
  - Summary: the ask's `summary`.
  - Args: `input`.
  - Reason: the decision trace.
  - Announce `approval_requested` and answer `pending`. The app repeats the call, which waits up to `wait` seconds each time, until the answer is `allow` or `deny`.

Other rules:

- A `fetch` that is allowed marks the run **tainted**.
- Once the agent has read something on the computer (a step or an allowed question of kind `read`, `search`, `execute` or `other`, in this turn or earlier in the session it continues), a `fetch` counts as tainted and asks ([ADR 0042](../adr/0042-a-local-agent-that-read-the-computer-asks-before-the-web.md)). Its edits don't.
- Deciding a local approval announces `approval_decided` and settles its tool execution, but **does not resume the run**: the run is waiting for the desktop, not for the approval.
- The approval expiry cron expires local approvals the same way (the app gets `deny`) and doesn't resume their runs.
- When a turn ends, its pending approvals become `expired`.

## The prompt (server)

One function builds `prompt`, with a test:

- Without `resumeSessionId`: the thread's last 30 messages, oldest first, each as `[Name] text` (bots as `[@handle]`), cut to fit 100000 characters from the oldest end.
- With `resumeSessionId`: only the messages after the previous turn's trigger.
- Then one closing paragraph: "You are @coder, a bot in BotDesk, working in this folder on the member's computer. Answer the last message. Your final message is posted in the chat as your reply."

`instructions` are the bot's instructions, with what any bot is told around them: see ["The bot's context"](local-agents-tools-contract.md#the-bots-context).

**Sessions.** `resumeSessionId` is the `agent_session_id` of the newest `succeeded` turn with the same thread, bot, agent and desktop, so a chat continues one agent session. A turn that fails to resume because the session is gone retries once without it (desktop side).

## Built: server notes

What building the server changed or settled (branch `feature/local-agents-server`):

- **Step events** take an optional `tool` (≤ 80, the agent's own tool name). The step's tool is `local.<agent>.<tool or kind>`. Step kinds outside the list count as `other`. Steps show in the saved reply as tool lines, with `args: {title}` and `result: {detail}`. When a turn ends, steps still `running` end with it: `succeeded` with a succeeded turn, otherwise `failed` ("The turn ended before this step did.").
- **Text events** from one `events` call that come in a row are sent as one `message_delta`. The reply is cut at 200000 characters.
- **Stop:** the first `events` call after the turn was cancelled answers `{stop: true}`, and later ones `409`. `finish` on an ended turn answers `204` and changes nothing; on a turn still `queued` it answers `409`.
- **`next`** offers only queued turns younger than `local_turn_wait_seconds` (older ones are about to expire). Each look locks the run row first, so two calls never take the same turn. A new turn also sends `pg_notify` with the desktop id on the run events channel, which wakes `next` calls waiting in other processes.
- **Errors and codes.** No desktop (or no requester), and an `expired` turn, fail the run with `error_code` `local_agent_unavailable`. A `failed` turn fails it with the turn's error and no code. The messages are: "Ali's PC didn't pick this up in 5 minutes. Is the BotDesk app open?" (from the setting), "Lost contact with Ali's PC.", "Ali's PC was unlinked.", and "Claude Code stopped without saying why." for a failed finish with no error. A turn that has worked for `local_turn_max_seconds + local_turn_lost_seconds` (without the time it waited for a person's answer or a teammate, ADR 0040) fails as a safety net: "Claude Code on Ali's PC ran past its 60 minutes limit." A succeeded turn with an empty reply posts "Claude Code finished without a reply."
- **Permissions.** A denial by the policy says "Not allowed at Read only." A denial by a person says "Denied by Ali.", and an expired one "Nobody answered in time." A local approval lasts `approval_expiry_hours`, like any other (ADR 0040). Only the desktop's owner (the turn's requester) may decide it, with `403` "Only the member whose computer this runs on can decide it." for anyone else, and `400` "Questions from a local agent can only be approved or denied." for `editedArgs` or `remember`. Its `argsSchema` and `alwaysAllow` are null. The level is the run's effective level read at that moment, the organization's ceiling included.
- **Sessions.** The previous turn's session is continued only while its trigger message is still in what the run reads. After `/new`, or once it has dropped out of the last 30 messages, the agent starts a fresh session with the whole window.
- **Prompt labels:** a message with no author (a routine's or a trigger's request) reads `[Someone]`, and one from a removed bot reads `[a bot]`.
- **The agents report** keeps known agents only, once each, named as BotDesk names them. An agent that isn't ready keeps no models. Model ids that don't match the pattern are dropped, then repeats, then everything past the first 100. A `sessionId` the app couldn't pass back (outside `^[A-Za-z0-9._:-]{1,200}$`) is not kept.
- **Bots.** An unknown agent answers `400` `"cursor" isn't a local agent we know.` A `desktop:` backup answers `422`. If a bot's model is changed to a local agent while a run is going, that run carries on with the new backup, or with the model it has: a local agent only ever takes a run's first step.
- **Providers.** `ProviderOut.kind` also takes `"desktop"`. The row is `{id: "desktop", kind: "desktop", name: "On your computer", connected: true, source: "member", keyHint: null}`. Model names come from the app's report (`Claude Code · Sonnet`), and each id is listed once, newest desktop first.
- **Desktop routes.** A missing, wrong or unlinked token answers `401` "This computer isn't linked any more. Link it again in Settings → Local agents." The rate limit is `429` with `Retry-After`. A turn counts as one of the run's steps.
- **Cron.** `expire_local_turns` runs every minute.

## Desktop app (apps/desktop)

```
src/local-agents/
  index.ts            LocalAgents: the one module main.ts and bridge.ts use (start, stop, state, link, unlink, detect, chooseFolder, openFolder, onChange)
  types.ts            AgentId, DetectedAgent (= LocalAgentOut), LocalTurn, TurnEvent, PermissionAsk/Answer, TurnFinish
  agents/
    adapter.ts        AgentAdapter interface + AgentEnv (injected: findExecutable, spawn, tmpDir, env)
    registry.ts       the five agents: program names, sign-in commands, which adapter
    claude-code.ts    detect + runTurn for Claude Code
    codex.ts          detect + runTurn for codex app-server
    acp.ts            generic ACP client, detect + runTurn for opencode, antigravity, copilot
  process/
    find-executable.ts PATH + PATHEXT search; login-shell PATH and common install folders on macOS/Linux
    spawn.ts          safe spawn: fixed args, checked values, .cmd/.bat through cmd.exe with quoting, kill the whole tree, timeouts
    json-rpc.ts       newline-delimited JSON-RPC peer (requests, notifications, server→client requests), with or without the "jsonrpc" field
  mcp-server.ts       the turn's local MCP server on 127.0.0.1: one secret address per endpoint
  permission-mcp.ts   its endpoint for Claude Code's permission prompt tool
  bot-tools.ts        its endpoint for the bot's own tools (local-agents-tools-contract.md)
  turn-waits.ts       whether a turn's agent only waits for a person or a teammate
  runner.ts           the loop: report agents, take turns, stream events, relay permissions and tool calls, finish
  server-api.ts       typed client for the desktop routes (fetch injected)
  link-store.ts       {desktopId, token, apiOrigin}, encrypted with safeStorage in userData
  settings-store.ts   {folder} in userData
tests/local-agents/   *.spec.ts (Playwright test runner, plain Node tests) + fixtures/fake-claude.js, fake-codex.js, fake-acp.js, fake-server.ts
```

```ts
interface AgentAdapter {
  readonly id: AgentId;
  detect(env: AgentEnv): Promise<DetectedAgent>;        // never throws; time-boxed; error → status "error" + detail
  runTurn(turn: TurnInput, io: TurnIO): Promise<TurnResult>;
}
interface TurnIO {
  emit(event: TurnEvent): void;                         // text | step | status | plan | session
  askPermission(ask: PermissionAsk): Promise<{ decision: "allow" | "deny"; message?: string }>;
  tools: TurnTools | null;                              // the bot's own tools, which run on the server
  signal: AbortSignal;                                  // stopped by the server, unlinked, quitting or out of time
}
interface TurnInput { turn: LocalTurn; folder: string; env: AgentEnv; version: string | null }
interface TurnResult { status: "succeeded" | "failed" | "cancelled"; reply: string; error?: string; sessionId?: string; usage?: { inputTokens: number; outputTokens: number }; limit?: { resetsAt: string | null; name: string } }
```

### Detection (per agent, all in parallel, on start, on "Check again" and every 10 minutes while linked)

**Finding the program.** Search PATH with PATHEXT on Windows. Add the usual install folders:

- Windows: `%USERPROFILE%\.local\bin` and `%APPDATA%\npm`.
- macOS and Linux: `~/.local/bin`, `~/.npm-global/bin`, `/opt/homebrew/bin`, `/usr/local/bin`, `~/.opencode/bin` and `~/.claude/local`.
- On macOS and Linux, also read PATH once from the login shell: `$SHELL -ilc 'printf %s "$PATH"'`, with a 5 s timeout. GUI apps don't get it.
- A `copilot` inside a VS Code `copilot-shim` folder counts as **not installed**: it installs the CLI interactively.

**Version.** `<program> --version`, 10 s.

**Sign-in, without reading credential files:**

- Claude Code: `claude auth status` gives JSON. Exit 0 with `loggedIn: true` is ready. `authMethod` gives the detail: `claude.ai` is "Signed in with your Claude plan", `api_key` is "Using an API key" and sets `usesApiKey`.
- Codex: `codex login status`, exit 0. Then `account/read` over app-server gives the plan type for the detail.
- ACP agents: `initialize`, then `session/new` in a temp folder. An error `-32000` (auth required) is `signed_out`.
- An `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` in the app's environment sets `usesApiKey` for Claude or Codex.

**Models:**

- Claude Code: fixed. `default` (Default), `sonnet`, `opus`, `haiku`, `fable`.
- Codex: `model/list` over `codex app-server`. Keep items that aren't `hidden`; use `displayName` as the name.
- ACP agents: the `configOptions` entry with `category: "model"` from `session/new`; its `options[].value` and `name`.
- Always add `default` first.

**Time limits.** 15 s per sign-in check and 30 s per model probe. Kill the probe process afterwards.

### Running a turn

**Folder.** `<folder>/<bot handle>`, created if missing. The folder defaults to `~/BotDesk`; people change it with a native folder picker.

**Claude Code:**

```
claude -p --output-format stream-json --verbose --include-partial-messages
  --model <model>                          (omitted for default)
  --permission-mode default                (plan when securityLevel is read-only; never bypassPermissions)
  --permission-prompt-tool mcp__botdesk__permission
  --mcp-config <temp file> --strict-mcp-config
  --append-system-prompt-file <temp file with instructions>
  [--resume <resumeSessionId>]
```

- The prompt is written to **stdin** as text, then stdin is closed.
- The child gets `MCP_TOOL_TIMEOUT=<maxSeconds*1000>` and `CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT=0`, so a long approval doesn't time out.
- The MCP config is `{"mcpServers":{"botdesk":{"type":"http","url":"http://127.0.0.1:<port>/mcp/<random secret>","timeout":86400000}}}` (a day: a person's time doesn't count for the turn's limit). The bot's own tools are a second server in it, `botdesk_tools`: see the [tools contract](local-agents-tools-contract.md).
- The permission tool takes `{tool_name, input, tool_use_id?}`. It returns one text content holding JSON: `{"behavior":"allow","updatedInput":<input>}` or `{"behavior":"deny","message":"…"}`.
- Map `tool_name` to a kind:
  - `Bash`: execute
  - `Edit`, `Write`, `MultiEdit`, `NotebookEdit`: edit
  - `Read`, `Glob`, `Grep`, `LS`: read
  - `WebFetch`, `WebSearch`: fetch
  - anything else: other
- Output:
  - `stream_event` `content_block_delta`/`text_delta` becomes `text`.
  - An `assistant` `tool_use` block becomes a `step` `running`. Its title comes from the tool name and input: the command, the file path or the query.
  - A `user` `tool_result` becomes a `step` `succeeded` or `failed` (`is_error`).
  - `result` gives `reply` (its `result` text, or the collected text), `sessionId` (`session_id`), `usage`, and failure when `is_error`. *Built (2026-12-23):* the input is `input_tokens` with both cache counts, and a turn with several results (a background command that finishes later) adds them up.
- *Built (2026-12-23), seen with the real 2.1.357:* `ToolSearch`, which looks up Claude Code's own tools, is no step: as a step it counted as having read the computer (ADR 0042). `AskUserQuestion`, `ScheduleWakeup` and `CronCreate` are off (`--disallowedTools`): they need its own window, or go off after its process has ended.

**Codex** (`codex app-server`):

- `initialize {clientInfo: {name: "botdesk", title: "BotDesk", version}}`, then the `initialized` notification.
- `thread/start {model, cwd, approvalPolicy: "untrusted", sandbox: "workspace-write" (read-only for Read only)}`. With a `resumeSessionId`, call `thread/resume` instead.
- `turn/start {threadId, input: [{type: "text", text: <instructions + prompt>}]}`.
- Map the agent message deltas to `text` and `item/started` and `item/completed` to steps. `turn/completed` ends the turn.
- Server requests:
  - `item/commandExecution/requestApproval` is kind `execute`.
  - `item/fileChange/requestApproval` is kind `edit`.
  - Answer `{decision: "accept" | "decline"}`.
- Cancel with `turn/interrupt`.
- *Built (2026-12-23), seen with the real 0.180.0:*
  - **Its helpers** (sub-agents) work on threads of their own, reported on the same connection. Their steps, questions and tokens belong to the turn; their words, plans and errors don't reach the chat.
  - **A message sent while it goes on working** (`delivery: "async"`, such as a question) is part of the reply, before its last words.
  - **`thread/resume` repeats the last turn's token usage**, so tokens are counted by turn id.
  - **Off, with the thread's `config`:** `features.goals` (a goal has Codex begin turns by itself), and `features.unified_exec_tty` (a program open for typing is asked about once, and then runs all that's typed into it; known from 0.154 on; an older Codex gets `features.unified_exec` off instead, which is all of its open programs).
  - **Web search, with `web_search` in the same `config`:** "cached", whatever the person's own Codex has, because "live" opens pages without asking (ADR 0042). `config/read` first says whether they switched it off; then it stays off.
- **Check every method and field name against the installed version first.** `codex app-server generate-ts --out <dir>` writes the exact types; read them, and don't trust this list over them.

**ACP agents:**

- `initialize {protocolVersion: 1, clientCapabilities: {fs: {readTextFile: false, writeTextFile: false}, terminal: false}, clientInfo}`.
- `session/new {cwd, mcpServers}`, or `session/load` with a `resumeSessionId` when `loadSession` is supported. `mcpServers` holds the bot's own tools ([tools contract](local-agents-tools-contract.md)), or nothing.
- `session/set_config_option {sessionId, configId: <the model option's id>, value}` unless the model is `default`.
- `session/prompt {sessionId, prompt: [{type: "text", text: <instructions + prompt>}]}`.
- `session/update` notifications:
  - `agent_message_chunk` becomes `text`.
  - `tool_call` and `tool_call_update` become `step` (title, kind, status).
  - `plan` becomes `plan`.
- `session/request_permission`: ask the server with the tool call's kind and title. Then pick the first option of kind `allow_once` on allow, or `reject_once` on deny. Never pick `allow_always`. Answer `{outcome: {outcome: "selected", optionId}}`, or `{outcome: {outcome: "cancelled"}}` when the turn is cancelled.
- Answer unknown client methods (`fs/*`, `terminal/*`) with JSON-RPC error `-32601`.
- `session/prompt`'s answer `stopReason` ends the turn. `cancelled` means cancelled; the rest succeed.
- Cancel with the `session/cancel` notification.
- OpenCode allows everything by default, so start it with `OPENCODE_CONFIG_CONTENT={"permission":{"edit":"ask","bash":"ask","webfetch":"ask","execute":"deny"}}` (`execute` is OpenCode 2's Code Mode, whose programs can fetch from the web without a question). Check that variable against OpenCode's docs or source first; if it differs, use a temp config file and the variable OpenCode documents.

**Safety in the app:**

- Programs and argument lists are fixed per agent.
- `model` must match `^[A-Za-z0-9._:/@+-]{1,120}$` and be in that agent's detected models, or be `default`.
- `resumeSessionId` must match `^[A-Za-z0-9._:-]{1,200}$`.
- The prompt and instructions never go on a command line.
- `.cmd` and `.bat` launchers run through `cmd.exe /d /s /c` with every argument quoted. Only checked values and paths reach it.
- Stop kills the whole process tree (`taskkill /T /F` on Windows, the process group elsewhere).
- Temp files go in a folder per turn under the OS temp folder and are deleted afterwards.
- At most 2 turns work at once. The app doesn't call `next` while 2 are working. A turn that only waits for a person or a teammate doesn't count, but there are at most 6 with a process.
- Events are batched every 250 ms, and adjacent `text` is merged.
- An empty `events` call goes out every 20 s while working.
- Network errors back off from 1 s to 30 s with jitter. BotDesk's own `401` forgets the link and the state becomes `unlinked`.

### Bridge (`window.botdesk.localAgents`, only for the server's own pages, like the rest of the bridge)

```ts
interface LocalAgentsBridge {
  getState(): Promise<LocalAgentsState>;
  detect(): Promise<LocalAgentsState>;                         // check the tools again
  link(input: { desktopId: string; token: string; apiOrigin: string }): Promise<LocalAgentsState>;
  unlink(): Promise<LocalAgentsState>;                         // forget the link here; the web deletes it on the server
  chooseFolder(): Promise<LocalAgentsState>;                   // native picker; cancel leaves it as it was
  openFolder(): Promise<void>;
  onChange(listener: (state: LocalAgentsState) => void): () => void;
}
interface LocalAgentsState {
  computerName: string;                  // the default desktop name, from os.hostname()
  platform: "win32" | "darwin" | "linux";
  appVersion: string;
  linked: boolean;
  desktopId: string | null;
  connection: "off" | "connecting" | "online" | "offline" | "unlinked";
  folder: string;
  detecting: boolean;
  agents: DetectedAgent[];               // same shape as LocalAgentOut
  activeTurns: { id: string; botName: string; agent: string; startedAt: string }[];
  secureStorage: boolean;                // false: the link lasts only until the app closes
}
```

`link` checks `apiOrigin`:

- It must be the window's server origin.
- When that server is `localhost` or `127.0.0.1`, any `http://localhost:<port>` or `http://127.0.0.1:<port>` is also allowed.
- It then calls `GET /desktop` with the token before saving it.

The token never goes back to the page.

## Desktop app updates, shown in the app (added 2026-12-18)

The owner asked that the app say when a new version arrives. The app still downloads updates from GitHub Releases by itself (electron-updater, `autoDownload` and `autoInstallOnAppQuit` stay on). It now reports every step to the page through `window.botdesk.updates`, with the same sender and origin checks as the rest of the bridge:

```ts
interface UpdatesBridge {
  getState(): Promise<UpdateState>;
  check(): Promise<UpdateState>;            // also the app menu's "Check for updates…"
  install(): Promise<void>;                 // restart and install, only when status is "ready"
  onChange(listener: (state: UpdateState) => void): () => void;
}
interface UpdateState {
  currentVersion: string;
  status: "idle" | "checking" | "up-to-date" | "available" | "downloading" | "ready" | "error" | "unsupported"; // unsupported: not an installed build
  version: string | null;        // the new version
  releaseNotes: string | null;   // plain text, ≤ 4000 chars
  releaseUrl: string | null;     // the GitHub release page
  percent: number | null;        // 0–100 while downloading
  checkedAt: string | null;
  error: string | null;
}
```

**Web:**

- A notice in the app shell:
  - While the update downloads: "BotDesk 0.3.0 is downloading · 42%".
  - When it's ready: "BotDesk 0.3.0 is ready", with **Restart to update** and **What's new** (the notes, plus a link to the release).
  - People can dismiss it for the session.
  - It never shows in a normal browser.
- A settings row shows the app version, with **Check for updates**.

`BOTDESK_FAKE_UPDATE=1` makes a development build walk through the steps with sample notes, so the notice can be built and tested without a release.

## Web (apps/web)

- **`lib/desktop.ts`:** typed wrappers for `localAgents`, safe to call in a browser. They are the only code that touches `window.botdesk`.
- **`data/types.ts`:** `LocalAgentId`, `LocalAgentStatus`, `LocalAgent`, `Desktop`, `LocalTurnState`. `RunStatus` gains `waiting_desktop`. The approval type gains `desktop`.
- **`data/store.ts`:**
  - Hooks: `useDesktops()` and `useLocalAgentsBridge()` (bridge state, live through `onChange`).
  - Actions: `linkThisComputer()` (POST, then `bridge.link`), `unlinkDesktop(id)` (DELETE, plus `bridge.unlink` when it's this computer) and `renameDesktop`.
  - Mock data for demo mode: one linked desktop with Claude Code and Codex ready, and OpenCode signed out.
- **Settings → Local agents** (`/settings/local-agents`), in the settings nav after "Models & keys":
  - **In a browser:** what it is in two sentences, then "Get the desktop app" (→ `/downloads`) and the member's linked desktops, with online state and Unlink.
  - **In the desktop app:**
    - A "This computer" card: Use this computer / connected state, name, and the working folder with Change and Open.
    - One row per tool: the tool's own logo (see "Tool logos"), name, version, status, and models count. Signed out shows the sign-in command with Copy. Ready shows its detail. When `usesApiKey`, it says an API key will be billed.
    - Check again.
    - A plain warning: "Tools work in this folder with your permissions. BotDesk asks you before they edit files or run commands, as your bot's security level says."
    - Other linked desktops below.
- **Model picker:**
  - An "On your computer" group for provider `desktop`.
  - When the member has no desktop, one quiet item: "Use your own Claude Code, Codex…" → `/settings/local-agents`.
  - When a `desktop:` model is chosen, a one-line note: "Runs on the computer of whoever asks. Set a backup model for everyone else."
- **Chat:** while a run is `waiting_desktop`, show the turn's state next to the bot's working indicator:
  - queued: "Waiting for Ali's PC…"
  - working: "Working in Claude Code on Ali's PC · 1:12", plus the last status.
- **Approvals:** for an approval with `desktop`, show "On Ali's PC · Claude Code" and hide Edit. "Always allow" shows when it's offered (ADR 0056), with nothing to change.

*Built (2026-12-23, ADR 0052):* **Add a computer that's always on**, in both modes (`features/local-agents/always-on-card.tsx`). Opening it asks for a link code (`actions.newLinkCode`) and shows what's needed and one command (`lib/always-on.ts`). While it's open the page asks for the desktops every 2.5 seconds, until there's an always-on one that wasn't there before and has reported its tools. Such computers have an "Always on" badge, and say to run `botdesk status` when they're offline.

## The `botdesk` command (ADR 0052)

*Built (2026-12-23).* `apps/desktop/src/command/` runs the same `LocalAgents` as the app, without Electron, on any computer with Node.js 22. What it's for and how people use it: [always-on-computer.md](../always-on-computer.md).

- **To the server it's a desktop like any other**: the same token, routes, polling and turns. Only linking differs (above), and `alwaysOn`.
- **The token** is in `~/.config/botdesk/botdesk-link.json` (mode 0600, in a folder of 0700). It's never printed. Only the command keeps it that way: the desktop app still has the keychain or nothing. An agent there runs as that person, so it can read the file, and not every tool asks before it reads. What it can't do is repeat it: the program (and the app) replaces the token in everything it sends for a turn (words, steps, questions, calls, the reply) with `bdd_…`. An agent that sets out to send it in another form still could; Unlink ends the token.
- **An agent's question that names the token's folder, the program, its launcher or what starts it** (the systemd unit, the launch agent) is asked as the riskiest kind, like one about a tool's own settings: that program is the one that asks.
- **Not with sudo:** `link` stops before it uses the code. As root itself it warns, and goes on.
- **One at a time:** the running one holds a socket (`~/.config/botdesk/live.sock`), which only that user can open. `status`, `start` and `stop` ask it how it's doing.
- **`start`** writes a systemd user unit or a launch agent, with the `PATH` the tools were found on and a few settings (`serviceEnv`), never a key. A crash or a restart of the computer starts it again; turns go on as after closing the app (ADR 0040).
- **The archive:** `node scripts/pack-command.mjs` packs what `dist/command/main.js` loads, with no dependencies. A desktop release holds it as `botdesk-command.tgz`, and every BotDesk web app leads there from `/downloads/botdesk-command.tgz`.
- **Tests:** `apps/desktop/tests/command/` runs the compiled command against the fake server; on GitHub also with the real systemd and launchd (the job **The command**). `apps/web/journeys/always-on.spec.ts` walks whole jobs with the packed command and the real Claude Code and Codex, stopped halfway and started again.

## Tool logos (added 2026-12-18, at the owner's request)

Each local agent is shown with its own logo, so people recognise their tools. The logo appears on its Settings row, its "On your computer" models and the chat line. The logos are inline SVG in one component, `LocalAgentLogo`, never loaded from another site at run time:

| Agent | Logo | Source | Licence of the drawing |
|---|---|---|---|
| `claude-code` | Claude's spark, `#D97757` | [Simple Icons](https://simpleicons.org) `claude` | CC0 |
| `codex` | OpenAI's mark, in the text colour | Simple Icons `openai` | CC0 |
| `opencode` | OpenCode's mark, in the text colour | Simple Icons `opencode` (from OpenCode's own `packages/identity/mark.svg`) | CC0 |
| `copilot` | GitHub Copilot's mark, in the text colour | Simple Icons `githubcopilot` (from GitHub's Primer icons) | MIT |
| `antigravity` | Antigravity's arch, in its own colours | Google's `https://antigravity.google/favicon.svg`, without its round background | Google's |

The logos are the trademarks of their owners and are used only to name the tool a member has installed. BotDesk doesn't claim to be any of these products or endorsed by their makers, and the page says so in one quiet line.

## Tests each part ships

- **API** (`tests/local_agents/`):
  - Link, list, rename and unlink.
  - The token works only on desktop routes, and a session cookie doesn't work on them.
  - The agents report, and the model list shows them only to their owner.
  - `next` with `wait=0`.
  - A run with a local model becomes `waiting_desktop` and gets a turn.
  - Events become `message_delta` and steps.
  - The permission policy for each level and kind, and that deciding a local approval doesn't resume the run.
  - `finish` succeeds the run with the reply.
  - Requester rules: another member gets the backup model, or a clear failure.
  - Expiry and lost-desktop paths, with and without a backup.
  - Stop gives `{stop: true}` and then `409`.
  - Recovery in `runs_to_pick_up`.
  - Use the stand-in model (`STAND_IN_MODEL=true`) for backups.
- **Desktop** (`tests/local-agents/`):
  - Each adapter against a fake program speaking its protocol (node scripts in `fixtures/`), including permissions and cancel.
  - The runner against a fake server.
  - Executable search and `cmd.exe` quoting, as a table of cases.
  - The link store with a fake `safeStorage`.
  - The bridge's origin checks.
- **Web** (vitest):
  - The bridge wrappers in a browser and in the desktop.
  - The Local agents page in both modes and every agent status.
  - The model picker group and its note.
  - The chat turn chip.
  - The approval card's desktop label.
