# Agent harness architectures: Codex, OpenCode, DeepSeek Harness, and which one BotDesk uses

> Researched 2026-12-04 from primary sources: source read on GitHub through the API at the commits below (never cloned), the official docs, and one paper. Blogs were used only as leads.
> This note is the **big picture**: what shape each harness has, with a diagram and a simple example for each. How features plug into a harness (hooks, tool registration, which permission voice wins) is in [agent-harness-design.md](agent-harness-design.md) and isn't repeated here.

**Read at**

| Harness | Repo | Commit | Licence |
|---|---|---|---|
| OpenAI Codex CLI | [openai/codex](https://github.com/openai/codex) (`codex-rs/`) | `c69fa8fee98a` | Apache-2.0 |
| OpenCode | [anomalyco/opencode](https://github.com/anomalyco/opencode) (was `sst/opencode`), branch `dev` | `eed42a360280` | MIT |
| DeepSeek Harness (dsh) | [deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness) | `841f76d3` | MIT |
| DeepSeek Super Agent prototype | [deepseek-ai/dsh-superagent-prototype](https://github.com/deepseek-ai/dsh-superagent-prototype) | `8c32a9dc` | MIT |
| Paper | [arXiv 2608.23953v1][paper], "Architectural Convergence in Three LLM Agent Harnesses" | v1, 25 Aug 2026 | |
| BotDesk | this repo, `apps/api/src/runtime/` | `10127dc` | MIT |

## TL;DR

Every harness runs the same small loop: **build the context → ask the model → run the tools it asks for → repeat until it just answers.** What differs is everything around that loop: where it runs, where it saves, and who may say yes to a risky action.

| | Codex | OpenCode | DeepSeek Harness | **BotDesk** |
|---|---|---|---|---|
| **Pattern** | Local engine with a message-queue protocol | Headless server with thin clients | Plugin microkernel ("everything is a plugin") | **Durable workflow graph on a server** |
| Language | Rust | TypeScript (Bun, Effect) | TypeScript (Node, Cordis) | Python (FastAPI, LangGraph) |
| Who uses it | One developer, on their machine | One developer, on their machine | One user | **Many teams at once** |
| Where the loop runs | In memory, in one process | One model call per step, history reloaded from the database | In the `agent-loop` plugin (swappable) | **Named graph steps, run by a job worker** |
| What is saved | JSONL session files + SQLite | SQLite event log | Append-only session log (JSONL or SQLite) | **Postgres: a checkpoint after every step, plus run events** |
| Safety | OS sandbox + approval policy | Permission rules (no OS sandbox) | Hooks + fail-closed approval + sandbox | **Security level × risk class × taint, one door for every tool, people approve in the app** |
| Survives a restart mid-run | No (resume the session by hand) | Yes (write-ahead claim) | Session can be resumed from the log | **Yes: a paused run is only rows** |

**Two direct answers:**

1. **Is DeepSeek Harness built on Codex's architecture? No.** It is DeepSeek's own TypeScript on the Cordis plugin framework. Codex appears only as an optional helper it can hand one task to, a hooks bridge, and one ported parser (`apply_patch`). See [section 3](#3-deepseek-harness-dsh).
2. **Which architecture does BotDesk use?** A **durable workflow graph**: the agent loop is a LangGraph state machine with named steps, checkpointed in Postgres after every step and moved forward by jobs on a queue, inside a multi-tenant web service. Of the three, it's closest to **OpenCode's run model** (saved inbox, resume after a crash), with **stricter safety** than any of them and **multi-tenancy** that none of them has. See [section 4](#4-botdesk).

---

## 1. OpenAI Codex CLI

**Pattern: a local engine with a message-queue protocol.** One Rust engine (`codex-core`) talks through a pair of queues: submissions in, events out. "Uses a SQ (Submission Queue) / EQ (Event Queue) pattern" ([protocol.rs][cx-proto-sq]). A JSON-RPC "app-server" wraps the engine, and every front end uses it: the terminal app, `codex exec`, the IDE extension and the desktop app. The terminal app depends on `codex-app-server-client`, not on `codex-core` ([tui/Cargo.toml][cx-tui-cargo]); it runs the app-server inside its own process ([README][cx-asc-readme]).

```mermaid
flowchart LR
  subgraph FE["Front ends"]
    TUI[Terminal app]
    EXEC["codex exec<br/>(headless)"]
    IDE[IDE / desktop]
  end
  FE -- "JSON-RPC<br/>thread → turn → item" --> AS[App-server]
  AS -- "submissions (Op)" --> CORE["codex-core<br/>turn loop, in memory"]
  CORE -- "events (EventMsg)" --> AS
  CORE <--> M["Model<br/>(Responses API)"]
  CORE --> SB["OS sandbox<br/>Seatbelt / bubblewrap / Windows"]
  CORE --> R[("rollout JSONL<br/>+ SQLite")]
```

**How a turn runs** ([turn.rs][cx-turn-doc], [loop][cx-turn-loop]): take any input typed mid-turn and run hooks → capture one view of context and tools → sample the model → if it called tools, run them and go round again; a plain message ends the turn.

**A simple example.** In a repo you type `codex "add a test for parse_date"`.

1. The terminal app sends `turn/start` to the in-process app-server, which passes an `Op` to the core.
2. The model calls `exec_command` with `rg parse_date`. The sandbox mode is `workspace-write`, so reading is fine and it runs at once.
3. The model calls `apply_patch` to add the test file, then `exec_command` with `cargo test`. Network is off by default ([docs][cx-doc-approvals]).
4. If the model wants something outside the sandbox (say, network access), it asks; with the default `on-request` policy, the app-server sends you an approval request ([protocol.rs][cx-approval-enum]).
5. The model answers with a message; the turn ends. Everything was written to `~/.codex/sessions/…/rollout-….jsonl` ([recorder.rs][cx-rec-path]); `codex resume` reopens it.

**Worth knowing:**

- **Few, generic tools:** a shell, `apply_patch`, `update_plan`, `view_image`, web search, `tool_search`, MCP, sub-agents. No read or grep tool; the model uses the shell ([handlers/][cx-handlers]).
- **Real OS sandboxing** is its strongest point: Seatbelt on macOS, bubblewrap + seccomp on Linux, a native sandbox on Windows ([docs][cx-doc-sandbox]).
- **Storage sits behind one trait,** `ThreadStore`; "Other storage implementations may live outside this repository" ([README][cx-ts]).
- **Compaction** at 90 % of the window; OpenAI models compact on the provider's side, others locally with a "handoff summary" ([turn.rs][cx-turn-compact], [prompt.md][cx-compact-prompt]).
- **OpenAI Responses API only** ([lib.rs][cx-wire]). Codex is an MCP client only; `codex mcp-server` was removed on 2026-09-05 ([commit][cx-mcpsrv-rm]).

---

## 2. OpenCode

**Pattern: a headless server with thin clients.** A TypeScript server (Bun, Effect) owns all the work and the data; the terminal app, web app, desktop app and editor integration (ACP) are clients over HTTP. "Client runtime code may depend on Schema and Protocol but never Core or Server" ([AGENTS.md][oc-agents-deps]). The CLI connects to a shared background server, or starts a private one ([server-connection.ts][oc-conn]).

```mermaid
flowchart LR
  subgraph CL["Clients"]
    T[Terminal app]
    W[Web app]
    D[Desktop]
    A["Editor (ACP)"]
  end
  CL -- "HTTP + OpenAPI<br/>POST /api/session/{id}/prompt" --> S[Server]
  S -- "one SSE feed<br/>/api/event" --> CL
  S --> RUN["Step runner<br/>one model call per step"]
  RUN <--> DB[("SQLite<br/>event log + tables")]
  RUN <--> M["Model<br/>(@opencode/ai, models.dev)"]
```

**How a step runs:** "Each step is one explicit `llm.stream` call that continues from reloaded history. Do not add an in-memory tool loop" ([AGENTS.md][oc-agents-step]). Tool calls are saved before they run, then the next step starts ([session spec][oc-spec-step]).

**A simple example.** In a project you run `opencode` and type "fix the failing login test".

1. The terminal app POSTs the prompt. The server saves it in the session's inbox and **answers at once**: "Returns once the message is queued, not when the agent finishes" ([docs][oc-doc-server]).
2. The coordinator wakes the session. Step 1: one model call from the saved history; the model calls `grep` and `read` (allowed by the default rules).
3. Step 2: the model calls `edit`, then `shell` with `bun test`. Each call is saved before it runs. Permission rules decide allow, ask or deny; there is no OS sandbox: "`shell` runs with the host user's filesystem, process, and network authority" ([permissions][oc-doc-perms]).
4. The web app open on the same session sees every step live on the SSE feed.
5. If the laptop crashes mid-run, a write-ahead claim resumes the session after restart; a tool left running is marked failed, never run twice ([session spec][oc-spec-exec]).

**Worth knowing:**

- **Event-sourced storage:** one SQLite file, an `event` table projected into session, message and part tables ([sql.ts][oc-event-sql], [session/sql.ts][oc-session-sql]).
- **Agents are config:** `build` and `plan` (which may not edit), sub-agents `general` and `explore`, hidden `compaction`, `title` and `summary` agents ([agents][oc-doc-agents]). Sub-agents always run in the background and report back when idle.
- **Its own model library,** `@opencode/ai`, speaks Chat Completions, Responses, Anthropic, Gemini, Bedrock and more; models.dev supplies the catalogue ([README][oc-ai]).
- **One slow client can't stall the others:** each SSE connection gets its own bounded queue ([event spec][oc-spec-events]).

---

## 3. DeepSeek Harness (dsh)

**Pattern: a plugin microkernel.** A small core, Cordis, holds one shared context. "Every part of the product is a plugin, including the model adapter, the tool registry, the session log, and the agent loop itself, so each is replaceable from configuration" ([architecture.md][ds-arch]). A *profile* (`web`, `headless`, `sdk`, `acp`) picks which plugins mount; a YAML patch can swap any of them.

**Is it built on Codex? No.** dsh is DeepSeek's own code. Codex appears in three small places only:

1. **A helper it can hand a task to:** the optional `dsh-subagent-codex` plugin, a "One-shot Codex subagent provider over the official app-server protocol", depends on `@openai/codex` 0.153.4 ([package.json][ds-codexjson]).
2. **A hooks bridge:** the experimental `dsh-hooks-codex` runs hook commands from a Codex `hooks.json` ([README][ds-hookscodex]).
3. **Borrowed code:** `dsh-fs-patch` ports Codex's `apply_patch` parser to TypeScript; those parts stay Apache-2.0 ([README][ds-fspatch]).

It hands work to Claude Code the same way. It also reuses pi's model library (`pi-ai`) for one adapter ([package.json][ds-piai]).

```mermaid
flowchart TB
  P["Profile: bundles + YAML patches<br/>(web, headless, sdk, acp)"] -- "chooses what mounts" --> CORE
  subgraph CORE["Cordis core: one shared context (ctx)"]
    direction LR
    LLM["ctx.llm<br/>model adapter"]
    TOOLS["ctx.tools<br/>tool registry"]
    LOG["session log<br/>append-only"]
    APPR["ctx.approval"]
    SB[sandbox]
    LOOP["agent loop<br/>(a plugin too)"]
  end
  UI["Web UI, Electron, SDK, ACP"] <--> CORE
  LOOP -. "may delegate one task" .-> SUB["Sub-agents: in-process,<br/>Codex, Claude Code, ACP"]
```

**How a turn runs** ([architecture.md][ds-arch], [agent-loop README][ds-loop]): claim queued input → build the system prompt (a `pre-step` hook may change or reject it) → log the messages and rebuild the model's history **from the log** → stream the model → run tool calls (up to 10 at once) through `tools/pre-execute` (allow, ask or deny) → log the results → repeat while tools owe a request.

**A simple example.** You run `npx @deepseek-ai/dsh web` and ask: "Rename the `utils` folder to `helpers` and fix the imports."

1. The `web` profile mounts its plugins: the DeepSeek model adapter, file and shell tools, the sandbox (`workspace-write`) and approval set to `ask`.
2. The loop logs your message, rebuilds history from the log, and streams the model.
3. The model calls the shell to move the folder. The hook says **ask**; the web UI shows it; you allow it once. The asked/decided pair goes into the log, which the model never sees ([approval][ds-approval]).
4. The model fixes imports with `apply_patch`; each result is logged.
5. No more tool calls: the turn ends. To use a different model or loop, change one row in `cordis.patch.yml`.

**Worth knowing:**

- **Approvals fail closed:** only `allowed-once` lets a call run; no answer means deny; guards can only deny ([tools][ds-tools]).
- **"Model-visible means logged":** every model request can be rebuilt from the append-only log. Compaction hides old events from the model's view but keeps them in the log ([architecture.md][ds-arch], [compaction][ds-compaction]).
- **Single-user:** a launch token becomes a cookie; nothing is multi-tenant ([public deployments][ds-publicdep]).
- **The Super Agent prototype** ("not an official DeepSeek product"): one router session talks to people; one worker session per ticket, each in its own git worktree; workers report through `orchestrator_report`. A deterministic check decides who may ask before the model does ([007][ds-saarch], [002][ds-saauth], [003][ds-saexec]).
- **Licence:** dsh is MIT, but its sibling `dsh-libreoffice-kit` is MPL-2.0, which is not on BotDesk's allowed list.

---

## 4. BotDesk

**Pattern: a durable workflow graph on a server.** The agent loop is a LangGraph state machine with named steps. It is saved to Postgres after every step and moved forward by jobs on a queue. It serves many teams at once, and every tool call passes one policy door.

```mermaid
flowchart LR
  W["Web app<br/>(browser)"] -- "message, approve" --> API["FastAPI<br/>/api/v1"]
  API -- "run + run_bot job<br/>(one transaction)" --> PG[("Postgres<br/>runs, jobs,<br/>checkpoints, run_events")]
  PG -- job --> WK["Worker<br/>runs the graph"]
  WK -- "checkpoint<br/>after every step" --> PG
  WK <--> LLM["Model<br/>(team's own key)"]
  WK <--> T["Plugins: Gmail, MCP,<br/>browser, computer…"]
  PG -- "NOTIFY → SSE" --> W
```

**The loop inside one run** ([graph/build.py](../../apps/api/src/runtime/graph/build.py)):

```mermaid
flowchart TD
  A[load_context] --> B["recall<br/>(mem0)"] --> C[call_model]
  C -- "only text" --> R[save_reply] --> M[remember] --> E((end))
  C -- "asks for a tool" --> P["prepare_call<br/>auto / ask / deny"]
  P -- auto --> X[execute_tool]
  P -- ask --> G["approval_gate<br/>run pauses"]
  G -- approved --> X
  G -- denied --> F
  P -- deny --> F[finish_call]
  P -- "team.handoff" --> H[hand_off]
  X --> F
  H --> F
  F -- "more calls" --> P
  F -- "all done" --> C
```

**A simple example.** Sara writes to her bot *Writer* (level: Ask before acting): "Email Ali the weekly report."

1. The API saves Sara's message, a queued run and a `run_bot` job in one transaction, and answers at once.
2. A worker takes the job. `load_context` reads the bot and the chat; `recall` asks mem0 and finds "Ali = ali@acme.dev".
3. `call_model`: the model asks for `gmail.send` to ali@acme.dev.
4. `prepare_call`: Ask before acting × `external-send` → **ask**.
5. `approval_gate` pauses the run. The checkpoint is in Postgres; the worker moves on to other work. Sara sees an approval card.
6. Sara clicks Approve. A new job resumes the run at `approval_gate`; it checks again, and `execute_tool` sends the email, once, recorded in `tool_executions`.
7. `call_model` again: "Done, I sent Ali the report." `save_reply` posts it; `remember` keeps anything worth remembering.

If the server restarts during step 5, nothing is lost: until someone decides, the run is only rows.

| Part | How BotDesk does it | Where |
|---|---|---|
| Process | Multi-tenant web service (FastAPI, `/api/v1`, Postgres); the Next.js web app is the client | [ADR 0003](../adr/0003-python-backend.md) |
| What starts a run | A chat message, routine, webhook or Gmail trigger saves a queued run and a `run_bot` job; one run at a time per chat | [runner.py](../../apps/api/src/runtime/runner.py), [jobs/tasks.py](../../apps/api/src/jobs/tasks.py), [ADR 0013](../adr/0013-the-job-queue-lands.md) |
| Durability | A checkpoint after every node; every node is safe to run twice; a tool runs at most once | [tool_pipeline.py](../../apps/api/src/runtime/tool_pipeline.py), [ADR 0004](../adr/0004-agent-runtime-and-safety.md) |
| Tools | Allowlisted plugins from Python entry points, one registry; MCP, browsers and cloud computers are plugins; big toolsets found on demand | [plugins/registry.py](../../apps/api/src/plugins/registry.py), [tool_search.py](../../apps/api/src/runtime/tool_search.py), [ADR 0024](../adr/0024-on-demand-tools.md) |
| Safety | validate → classify risk → policy (level × risk × taint) → auto/ask/deny → execute → record; Always allow only turns ask into auto; four levels | [policy.py](../../apps/api/src/runtime/policy.py), [approval_rules.py](../../apps/api/src/runtime/approval_rules.py), [ADR 0030](../adr/0030-full-access-security-level.md) |
| Context and memory | Prompt from instructions, memories, skills and chat; old tool results cut short; old chat summarised; mem0 scoped by code, never by the model | [prompt.py](../../apps/api/src/runtime/prompt.py), [compaction.py](../../apps/api/src/runtime/compaction.py), [memory.py](../../apps/api/src/runtime/memory.py) |
| Many agents | Hand tasks to teammate bots; the run pauses in `wait_for_tasks` until they end | [graph/handoffs.py](../../apps/api/src/runtime/graph/handoffs.py), [ADR 0014](../adr/0014-handoffs-and-tasks.md) |
| Models | LangChain chat models with each team's keys, backup model, prompt caching, retries for refused tool calls and too-big requests | [chat_model.py](../../apps/api/src/runtime/chat_model.py), [graph/model_call.py](../../apps/api/src/runtime/graph/model_call.py) |
| Live updates | Events saved in `run_events`; Postgres `NOTIFY` wakes the chat's SSE streams in any process | [event_bus.py](../../apps/api/src/runtime/event_bus.py) |

---

## 5. Where BotDesk sits

**Against the paper's "middle form".** The paper compares LangChain's deepagents, pi and dsh, and finds they converge on five parts ([§5.1][paper]). BotDesk has most of them:

| Part of the middle form | BotDesk today |
|---|---|
| A commodity loop | ✅ LangGraph, like deepagents |
| An append-only session record | 🟡 `run_events` and checkpoints, but a model request isn't rebuilt from one log |
| Model quirks kept as data | 🟡 Prices are data; provider quirks live in code (`chat_model.py`) |
| Progressive disclosure of context | ✅ On-demand tools (`find_tools`), skills loaded on use (`read_skill`) |
| Explicit extension seams | 🟡 Plugins for tools; no seams for run features yet ([agent-harness-design.md §3](agent-harness-design.md#3-a-seam-design-for-botdesk-run-features)) |

**What BotDesk has that none of the three has:**

- **Many teams in one service,** with memory, keys and approvals scoped per team in code.
- **Runs that wait for people without a process waiting:** an approval can take three days, and the run is only rows.
- **Approvals as a product feature:** cards in the chat, an Approvals page, reminders, Always allow rules, four security levels.

**Worth taking, ranked:**

1. **Fail-closed approval outcomes, logged as asked/decided pairs** (dsh). Fits our policy and makes the audit trail exact. (S)
2. **Encode each live event once, with a bounded queue per SSE connection** (OpenCode). Protects every chat from one slow browser. (S)
3. **"Model-visible means logged"** (dsh): build each model request only from saved state, so any run can be replayed exactly; compaction would then hide old events instead of cutting them. (M)
4. **A deterministic check on who may ask a bot, before the model** (dsh Super Agent), with the policy version saved on the run. Useful for webhooks and Gmail triggers. (S–M)
5. **The in-process app-server pattern** (Codex) for the Electron desktop app: the same API in one process, no network hop. (M, when the desktop app starts)

**Not taking:**

- **An OS sandbox like Codex's:** our tools run in the cloud (cloud computers, browsers), not on the user's machine.
- **Replacing LangGraph with our own loop:** the paper finds the loop is a commodity; our effort belongs in the log, the seams and approvals.
- **Anything MPL-2.0** from DeepSeek's sibling repos.

## 6. Proposal: a more powerful BotDesk architecture

> A proposal for the owner to accept or change; nothing here is built yet. It keeps what already works (LangGraph, Postgres, the one tool door, mem0) and adds the structure the strongest harnesses share. The bots' new abilities (work notes, helpers, coding agents, learning from corrections) are in [agent-next-level-plan.md](agent-next-level-plan.md); this is the frame they plug into.

**The idea in one line:** a durable graph (what we have) + a feature kernel (DeepSeek's "everything is a plugin", but inside our fixed nodes) + a run log that can replay any run (dsh, OpenCode) + workers that each get their own context and computer (the Super Agent, Codex and OpenCode sub-agents).

```mermaid
flowchart TB
  subgraph IN["1 · Ways in"]
    CH["Web chat · desktop app"]
    TR["Routines · webhooks · Gmail"]
  end
  IN --> AD["2 · Admission 🆕<br/>saved inbox + who-may-ask check<br/>policy version on the run"]
  AD --> Q[("3 · Job queue ✅<br/>Postgres, N workers")]
  Q --> ENG
  subgraph ENG["4 · Run engine ✅ LangGraph, a checkpoint per step"]
    K["Fixed nodes ✅<br/>names never change"]
    F["Run features 🆕<br/>context · check_call · shape_answer · lifecycle"]
    K <--> F
  end
  ENG --> DOOR["5 · One tool door ✅<br/>policy → approval (fail-closed 🆕) → run once"]
  DOOR --> TOOLS["Tools ✅ Gmail · MCP · browser · computer<br/>+ coding-agent workers 🆕"]
  ENG <--> MG["6 · Model gateway<br/>keys · backup · cache ✅<br/>waits on rate limits · quirks as data 🆕"]
  ENG <--> MEM["7 · Memory ✅<br/>mem0 · skills · summaries"]
  ENG --> LOG[("8 · Run log 🆕<br/>every model request rebuildable")]
  LOG --> OBS["9 · Replay · evals · audit · live SSE"]
```

**Lead and workers,** for big tasks (builds on handoffs, ADR 0014):

```mermaid
flowchart LR
  P[People] <--> L["Lead bot<br/>talks to people, plans,<br/>approvals go here"]
  L -- "task + limits" --> W1["Worker bot<br/>own context"]
  L -- "task + limits" --> W2["Worker bot<br/>own context +<br/>cloud computer"]
  W2 -. "may run" .-> CA["Coding agent<br/>Claude Code · Goose · Codex · OpenCode"]
  W1 -- "short report" --> L
  W2 -- "summary + diff + cost" --> L
```

**Phases** (S = days, M = 1–2 weeks, L = more):

| Phase | What | Learned from | Size |
|---|---|---|---|
| **A · A safe kernel** | 1. Harness contract tests: a scripted fake model, a snapshot of node names, "a check can only tighten" tests. 2. A `check_call` seam that can only tighten and fails closed to *ask*. 3. Approval outcomes as a closed, fail-closed set, logged as asked/decided pairs. 4. Wait on rate limits using the provider's retry-after, and say how long. | dsh, Codex, [harness design §5](agent-harness-design.md#5-ranked-harness-improvements) | S each |
| **B · The feature kernel** | 1. Run features inside the fixed nodes: context builders, `shape_answer`, lifecycle hooks. 2. One registry and one node for tools answered in the graph. 3. Typed live events, encoded once, a bounded queue per SSE connection. | dsh, Goose, OpenCode | M |
| **C · The run log** | 1. Every model request built only from saved state, so any run replays exactly; compaction hides instead of cutting. 2. Evals from real runs. 3. An admission check before the model (who may ask a bot through a webhook or Gmail), with the policy version saved on the run. | dsh, OpenCode, Super Agent | M |
| **D · A team of workers** | 1. Helpers as child runs with their own context (plan item 8). 2. Coding-agent workers on cloud computers (plan item 11), each with turn, cost and time limits set before it starts. | Super Agent, Codex and OpenCode sub-agents | L |
| **E · Desktop** | The same API inside the Electron app, in one process. | Codex app-server | M |

**Decisions for the owner:**

1. Accept this frame, and the order A → B → C → D → E.
2. Phase A first (each step small, tested, pushed on its own), or go straight to one of the bigger phases.

## Sources

- **Codex** (`c69fa8fee98a`):
  - [protocol.rs][cx-proto-sq]
  - [tui/Cargo.toml][cx-tui-cargo]
  - [app-server-client README][cx-asc-readme]
  - [turn.rs][cx-turn-doc]
  - [thread-store README][cx-ts]
  - [tool handlers][cx-handlers]
  - [model-provider-info lib.rs][cx-wire]
  - [commit removing mcp-server][cx-mcpsrv-rm]
  - docs: [sandboxing][cx-doc-sandbox], [approvals][cx-doc-approvals]
- **OpenCode** (`eed42a360280`):
  - [AGENTS.md][oc-agents-deps]
  - [server-connection.ts][oc-conn]
  - [session spec][oc-spec-exec]
  - [event-stream spec][oc-spec-events]
  - [event/sql.ts][oc-event-sql]
  - [@opencode/ai README][oc-ai]
  - docs: [server][oc-doc-server], [permissions][oc-doc-perms], [agents][oc-doc-agents]
- **DeepSeek Harness** (`841f76d3`):
  - [architecture.md][ds-arch]
  - [agent-loop README][ds-loop]
  - [tools][ds-tools]
  - [approval][ds-approval]
  - [compaction][ds-compaction]
  - [subagent-codex package.json][ds-codexjson]
  - [public deployments][ds-publicdep]
  - Super Agent docs: [002][ds-saauth], [003][ds-saexec], [007][ds-saarch]
- **Paper:** [arXiv 2608.23953v1][paper]
- Fuller research notes, one claim per link, were made for this note; the earlier seam study is [agent-harness-design.md](agent-harness-design.md).

[paper]: https://arxiv.org/html/2608.23953v1
[cx-proto-sq]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/protocol/src/protocol.rs#L3
[cx-tui-cargo]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/tui/Cargo.toml
[cx-asc-readme]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/app-server-client/README.md
[cx-turn-doc]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/core/src/session/turn.rs#L214
[cx-turn-loop]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/core/src/session/turn.rs#L553
[cx-turn-compact]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/core/src/session/turn.rs#L1910
[cx-compact-prompt]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/prompts/templates/compact/prompt.md
[cx-approval-enum]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/protocol/src/protocol.rs#L1186
[cx-rec-path]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/rollout/src/recorder.rs#L1673
[cx-ts]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/thread-store/README.md
[cx-handlers]: https://github.com/openai/codex/tree/c69fa8fee98a/codex-rs/core/src/tools/handlers
[cx-wire]: https://github.com/openai/codex/blob/c69fa8fee98a/codex-rs/model-provider-info/src/lib.rs#L113
[cx-mcpsrv-rm]: https://github.com/openai/codex/commit/531f3836a1e3
[cx-doc-sandbox]: https://learn.chatgpt.com/docs/sandboxing
[cx-doc-approvals]: https://learn.chatgpt.com/docs/agent-approvals-security
[oc-agents-deps]: https://github.com/anomalyco/opencode/blob/eed42a360280/AGENTS.md#L2
[oc-agents-step]: https://github.com/anomalyco/opencode/blob/eed42a360280/AGENTS.md#L226
[oc-conn]: https://github.com/anomalyco/opencode/blob/eed42a360280/packages/cli/src/services/server-connection.ts#L27
[oc-doc-server]: https://opencode.ai/docs/server
[oc-doc-perms]: https://opencode.ai/docs/permissions
[oc-doc-agents]: https://opencode.ai/docs/agents
[oc-spec-step]: https://github.com/anomalyco/opencode/blob/eed42a360280/specs/v2/session.md#one-step-may-have-several-physical-attempts
[oc-spec-exec]: https://github.com/anomalyco/opencode/blob/eed42a360280/specs/v2/session.md#execution-is-process-local
[oc-spec-events]: https://github.com/anomalyco/opencode/blob/eed42a360280/specs/v2/event-stream-architecture.md
[oc-event-sql]: https://github.com/anomalyco/opencode/blob/eed42a360280/packages/core/src/event/sql.ts
[oc-session-sql]: https://github.com/anomalyco/opencode/blob/eed42a360280/packages/core/src/session/sql.ts
[oc-ai]: https://github.com/anomalyco/opencode/blob/eed42a360280/packages/ai/README.md
[ds-arch]: https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/docs/architecture.md
[ds-loop]: https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/packages/core/agent-loop/README.md
[ds-tools]: https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/docs/subsystems/tools.md
[ds-approval]: https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/docs/subsystems/approval.md
[ds-compaction]: https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/docs/subsystems/compaction.md
[ds-codexjson]: https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/packages/subagent/subagent-codex/package.json
[ds-hookscodex]: https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/packages/experimental/hooks-codex/README.md
[ds-fspatch]: https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/packages/fs/fs-patch/README.md
[ds-piai]: https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/packages/llm/llm-pi-ai/package.json
[ds-publicdep]: https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/docs/user/guide/public-deployments.md
[ds-saauth]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/002-authorization.md
[ds-saexec]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/003-execution.md
[ds-saarch]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/007-architecture.md
