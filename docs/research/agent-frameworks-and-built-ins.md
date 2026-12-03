# Agent frameworks and built-in features: what could make BotDesk's bots stronger

> Researched 2026-12-03 from primary sources only: official docs, source repositories, package indexes and licences. Versions are the newest found that day. **Beta** marks anything its owner calls beta, preview or experimental.
> Scope: BotDesk's agent runtime (`apps/api/src/runtime/graph/build.py`, [backend guide](../backend/README.md)). Memory frameworks are covered in [agent-memory.md](agent-memory.md), and coding agents on bot computers in [coding-agents-on-bot-computers.md](coding-agents-on-bot-computers.md). This file doesn't repeat them.

## TL;DR

1. **No framework should replace our graph.** Deep Agents, LangChain's `create_agent`, the OpenAI Agents SDK, Google ADK and the others each run tools through their own tool executor. Using one as the runtime would open a second path for tool calls, beside `prepare_call → approval_gate → execute_tool`. Their approval features are also weaker than ours: per-tool yes/no, with no risk classes, taint, ceiling, expiry or rule about who decides. LangChain middleware only plugs into `create_agent` ([custom middleware](https://docs.langchain.com/oss/python/langchain/middleware/custom)). So the way forward is to **copy their patterns into our own nodes**. We can use library pieces that don't run tools: model features, LangGraph options and `langchain-core` helpers.
2. **The cheapest big win is prompt caching, and Claude bots don't get it today.** We keep the start of every prompt stable so providers can cache it ([ADR 0024](../adr/0024-on-demand-tools.md), `compaction.py`). But Anthropic caches only when the request asks for it, and we never ask. `langchain-anthropic` ≥ 1.4.0 (we have 1.7.10) takes one argument, `cache_control={"type": "ephemeral"}`, and moves the cache breakpoint forward as the run grows ([LangChain Anthropic docs](https://docs.langchain.com/oss/python/integrations/chat/anthropic)). A cache read costs 0.1× the normal input price, or 0.05× on Opus/Sonnet 5.5 ([Anthropic prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)). Our cost tracking must then price cached tokens separately.
3. **The real capability gap is context.** Deep Agents and Claude Code give an agent three things we lack: (a) **helpers**, sub-agents of the same bot that work in a clean context and return only a summary, (b) large results **offloaded where the bot can read them again**, and (c) **summarization inside a run**, triggered by the model's real context size. Today our handoffs go only to *other* bots, and the children of one chat run one at a time. Old results are cut to 600 characters and can't be read again. Our limits count characters, not tokens, whatever the model.

**Top 5 to adopt:**

1. Turn on prompt caching and price cached tokens.
2. Token-aware context budgets based on each model's window, with retry-on-overflow.
3. Helpers: sub-agents of the same bot, built on the handoff machinery, able to run in parallel.
4. Offloaded results the bot can re-read.
5. Summarization inside a run that keeps taint and denials intact.

The full ranked list of 10 is in [section 6](#6-ranked-the-10-best-things-for-botdesk-to-adopt).

---

## 0. What BotDesk already has

Pick the gaps against this baseline, not against a blank page.

| Capability | BotDesk today | Where |
|---|---|---|
| Hand-built LangGraph graph, Postgres checkpoints, `durability="sync"` | Yes. A run resumes after restarts, approvals and handoffs | `graph/build.py`, `runner.py` |
| Approvals | Yes, and stronger than any library found. 3 levels × 7 risk classes, taint, the org's security ceiling (re-read before every tool call), edited arguments, expiry, *Always allow* rules, who may decide | ADR 0004, 0026; backend guide "Tools and approvals" |
| Idempotent tool calls, "outcome unknown" stops | Yes. `tool_executions` keyed by run + tool call id, `needs_attention` | ADR 0004 §2 |
| Planning tool | Yes. `update_plan` (≈ `write_todos`) | `runtime/plans.py` |
| Tool search for big toolsets | Yes. `find_tools`, BM25 (≈ langgraph-bigtool) | ADR 0024 |
| Skills, progressive disclosure | Yes. `read_skill` (Agent Skills format) | ADR 0025 |
| Delegating to another bot, in the background, results returned | Yes. `team.handoff`, the parent waits in `wait_for_tasks` | ADR 0014 |
| Parallel read-only tool calls | Yes. "Reads together" (`run_reads`, `asyncio.gather`) | backend guide "Loop's guard rails" |
| Loop guard, step and time limits, budgets, output cap | Yes. `loop_guard.py`, `maxSteps`, `maxMinutes`, monthly budgets, `max_tokens` from the budget | backend guide |
| Backup model | Yes. Switches only when nothing has reached the chat yet | `chat_model.py` |
| Compaction | Partly. Fixed thresholds in **characters**: older results are cut to 600 characters once all results pass 100,000, the latest 3 stay whole, and one result is cut at 12,000. Nothing can be read again | `compaction.py`, `tool_pipeline.fit` |
| Chat summaries | Yes, *between* runs (every 20 messages). Nothing summarizes inside a long run | ADR 0019 |
| Prompt caching | The prefix is kept stable, but no `cache_control` is sent, and prices ignore cache discounts | `prompt.py`, `pricing.py` |
| Evals | 16 cases, checked by tools used and approvals asked | `apps/api/evals` |

---

## 1. LangChain Deep Agents (`deepagents`)

### What it is

- An "agent harness" built on LangGraph, MIT-licensed, Python and JS ([GitHub](https://github.com/langchain-ai/deepagents)). Version **0.7.44, 2026-12-01**, still 0.x and released every few days ([PyPI](https://pypi.org/project/deepagents/)).
- **Relation to Claude Code:** the README says it is inspired by Claude Code and aims to find what makes Claude Code general-purpose and push that further ([GitHub](https://github.com/langchain-ai/deepagents)). LangChain also ships "Deep Agents Code", a terminal coding agent. Its own comparison with the Claude Agent SDK lists these differences ([comparison](https://docs.langchain.com/oss/python/deepagents/comparison)):
  - Deep Agents works with any model provider. The Claude Agent SDK works with Claude only.
  - Deep Agents has pluggable storage backends.
  - It includes a multi-tenant agent server. With the Claude Agent SDK, you build that layer yourself.
- `create_deep_agent(...)` returns a **`CompiledStateGraph`**, an ordinary compiled LangGraph graph. It takes 18 parameters, including `tools`, `middleware`, `subagents`, `skills`, `memory`, `permissions`, `backend`, `interrupt_on`, `checkpointer` and `store` ([reference](https://reference.langchain.com/python/deepagents/graph/create_deep_agent)).

### What it brings

| Built-in | How it works | Source |
|---|---|---|
| **Planning** | `TodoListMiddleware` → `write_todos`. **Opt-in since v0.7** (2026-07-24). It was on by default before | [harness](https://docs.langchain.com/oss/python/deepagents/harness), [changelog](https://docs.langchain.com/oss/python/releases/changelog) |
| **Virtual file system** | `FilesystemMiddleware`: `ls`, `read_file`, `write_file`, `edit_file`, `delete`, `glob`, `grep`. `execute` only runs on sandbox backends | [overview](https://docs.langchain.com/oss/python/deepagents/overview), [reference](https://reference.langchain.com/python/deepagents/graph/create_deep_agent) |
| **Backends** | `StateBackend` (default: files live in the thread's state), `StoreBackend` (a LangGraph Store, across threads), `CompositeBackend` (routes by path prefix), `FilesystemBackend`, `LocalShellBackend`, sandbox backends. The docs warn that `FilesystemBackend` and `LocalShellBackend` are not for web servers. `StoreBackend` without a namespace factory shares storage between all users | [backends](https://docs.langchain.com/oss/python/deepagents/backends) |
| **Sub-agents** | A `task` tool with a default `general-purpose` sub-agent. Each sub-agent has `name`, `description`, `system_prompt`, `tools`, `model`, `middleware`, `interrupt_on`, `skills` and `permissions`. Only the result comes back to the parent, as one tool result. Several `task` calls in one turn run in parallel. `CompiledSubAgent` wraps any compiled graph that has a `messages` key. **Fork mode** (the sub-agent inherits the parent's history and keeps its prompt cache) is **beta** (≥ 0.7.13) | [subagents](https://docs.langchain.com/oss/python/deepagents/subagents) |
| **Async sub-agents** | `start_async_task`, `check_async_task`, `update_async_task`, `cancel_async_task`, `list_async_tasks`. They need an Agent Protocol server, and their notifications need Agent Server. Several parts are **beta** | [async subagents](https://docs.langchain.com/oss/python/deepagents/async-subagents) |
| **Summarization** | At **85 %** of the model's `max_input_tokens` (from its model profile). It keeps the latest 10 % of tokens, or falls back to 170,000 tokens and 6 messages. On `ContextOverflowError` it summarizes and retries. The saved `state["messages"]` is not changed | [context engineering](https://docs.langchain.com/oss/python/deepagents/context-engineering) |
| **Offloading** | Tool results **over 20,000 tokens** go to the backend as a file. The model gets the path plus the first 10 lines and can read or grep the file later. Large tool-call inputs (file writes) are offloaded the same way | [context engineering](https://docs.langchain.com/oss/python/deepagents/context-engineering) |
| **Prompt caching** | On by default for Anthropic and Bedrock models (`AnthropicPromptCachingMiddleware`) | [harness](https://docs.langchain.com/oss/python/deepagents/harness), [customization](https://docs.langchain.com/oss/python/deepagents/customization) |
| **Human in the loop** | `interrupt_on={tool: True/False/config}`, with decisions approve, edit, reject or `respond`. A `when` predicate decides per call. A checkpointer is required. `FilesystemPermission(mode="interrupt")` asks before writes to matching paths | [HITL](https://docs.langchain.com/oss/python/deepagents/human-in-the-loop) |
| **Skills, memory** | `SkillsMiddleware` (Agent Skills). `MemoryMiddleware` reads `AGENTS.md` files | [customization](https://docs.langchain.com/oss/python/deepagents/customization) |

The default middleware runs in this order ([customization](https://docs.langchain.com/oss/python/deepagents/customization)):

1. Filesystem
2. SubAgent
3. Summarization
4. PatchToolCalls
5. AsyncSubAgent
6. Your middleware
7. Profile extras
8. Skills
9. Prompt caching
10. Memory
11. HumanInTheLoop
12. UnsupportedContent
13. ModelRefusal
14. Excluded-tool filtering

### How it could plug into our graph, and why we shouldn't

Mechanically it fits. A compiled graph can be a node of ours, or be called from one of our nodes. Interrupts inside a subgraph reach the top graph, and a per-call subgraph shares the parent's checkpointer ([subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs)). There are three ways to do it:

| Option | What happens to our safety model |
|---|---|
| **A. Deep agent as a subgraph node, with our tools passed in** | **Breaks it.** Its tool node calls our tools directly. `prepare_call`, the policy, `approval_gate`, `recheck_call`, `tool_executions`, loop guard, reads together, usage per model call, budget checks and our streaming would all be skipped. Its `interrupt_on` is per tool name, with no risk classes, taint or ceiling. |
| **B. Same, but each tool is wrapped so its body runs our pipeline** (prepare → `interrupt()` if *ask* → execute) | Possible, but it repeats our graph inside a tool function. On resume a node restarts from its first line ([interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)), so every wrapped tool would have to be safe to run twice. Our design keeps the pause (`approval_gate`) and the side effect (`execute_tool`) in separate nodes for exactly that reason (ADR 0004 §4.1). Model calls inside the deep agent would also need budget checks and usage records added through middleware. |
| **C. Copy the patterns into our own nodes** (recommended) | Nothing changes. Helpers become child runs. Offloading becomes a no-side-effect node like `find_tools`. Summarization happens in `call_model`. |

**Verdict:** take Deep Agents' ideas, not its runtime. Planning and skills are already done. The rest is in section 6 as items 3, 4 and 5: helpers, offload and re-read, summarization.

---

## 2. LangChain 1.x agents and middleware

`create_agent` builds a model ↔ tools loop on LangGraph. **Middleware** changes it at fixed points:

- node-style hooks: `before_agent`, `before_model`, `after_model`, `after_agent`
- wrap-style hooks: `wrap_model_call`, `wrap_tool_call`, which may run the call zero, one or several times
- `jump_to`: `end`, `tools` or `model`

([custom middleware](https://docs.langchain.com/oss/python/langchain/middleware/custom)). The docs only show middleware attached through `create_agent(middleware=[...])`, so for a hand-built graph like ours it's a catalogue of patterns, not drop-in parts. `langchain` is at **1.5.0** (2026-11-11). That release added decision models and two **beta** middlewares ([changelog](https://docs.langchain.com/oss/python/releases/changelog)). We're on 1.5.0.

| Middleware ([built-in list](https://docs.langchain.com/oss/python/langchain/middleware/built-in)) | What it does | BotDesk today | Gap or idea |
|---|---|---|---|
| `SummarizationMiddleware` | Summarizes older history at a trigger: `("tokens", N)`, `("fraction", F)` (from the model profile) or `("messages", N)`. Keeps 20 messages by default | Between runs only (ADR 0019) | **Gap:** inside a run, triggered by tokens. → item 5 |
| `HumanInTheLoopMiddleware` | `interrupt_on` per tool. Decisions approve, edit, reject or `respond`. `interrupt_mode="per_call"` (≥ 1.4.6) is the advice for new agents. The docs say not to use `respond` to deny a tool with side effects ([HITL](https://docs.langchain.com/oss/python/langchain/human-in-the-loop)) | Ours is stronger: risk × level × taint × ceiling, a recheck after approval, expiry, who decides | None. Keep ours. |
| `ModelCallLimitMiddleware` | `thread_limit` and `run_limit` on model calls | `maxSteps`, `maxMinutes`, Continue | None |
| `ToolCallLimitMiddleware` | Limits per tool or overall, per run or thread. `exit_behavior` is continue, error or end | No per-tool limit. "A tool-calls-per-run limit" is on our own *Not yet* list | **Gap.** → item 7 |
| `ModelFallbackMiddleware` | Tries other models when the main one fails | Backup model (safer: only if nothing streamed yet) | None |
| `ModelRetryMiddleware` / `ToolRetryMiddleware` | Retries with backoff | Provider SDK `max_retries=2`. No tool retry | Retry only `read` and idempotent tools. → item 6 |
| `ToolErrorMiddleware` | Tool exceptions become messages the model sees | Yes ("The tool failed: …") | None |
| `ModelRefusalMiddleware` | Raises `ModelRefusalError` when the model refuses (≥ 1.4.9) | No | Small: show a refusal as a refusal, not as an answer |
| `PIIMiddleware` | Detects email addresses, cards and other personal data, then blocks, redacts, masks or hashes it in input, output and tool results | No (LangSmith *Hide message contents* only) | Optional. Redact traces and memories, never approval cards |
| `TodoListMiddleware` | `write_todos` | `update_plan` | None |
| `LLMToolSelectorMiddleware` | A cheap model picks tools before each call | Rejected in ADR 0024 in favour of BM25 | None |
| `ProviderToolSearchMiddleware` | The provider's own server-side tool search (Anthropic and OpenAI only) | ADR 0024 keeps it as a later option for Claude | Later |
| `ContextEditingMiddleware` (`ClearToolUsesEdit`: trigger 100,000 tokens, keep 3) | Clears old tool results | Same idea, but in characters (100,000 chars, keep 3) | Count tokens, not characters. → item 2 |
| `ModelRouterMiddleware` **(beta)** | A decision model picks a model per run | No | → item 10 |
| `AutoModeMiddleware` **(beta)** | A classifier blocks risky calls (risk ≥ 0.5). It sees the call, the tool description and up to 30 recent messages, never asks a person, and is meant to be paired with HITL ([reference](https://reference.langchain.com/python/langchain/agents/middleware/auto_mode/AutoModeMiddleware)) | Deterministic policy only | Only as an extra check that can make things *stricter*. → item 9 |
| `LLMToolEmulator` | A model makes up tool results, for tests | Stand-in model and demo plugin | Evals of real plugins without real accounts. → item 8 |
| `ShellToolMiddleware`, `FilesystemFileSearchMiddleware` | A shell and glob/grep on the host | Cloud computers (ADR 0020) | Out of scope here |
| Anthropic: `AnthropicPromptCachingMiddleware` (`ttl` `5m` or `1h`) | Marks the system prompt and the last tool, and passes `cache_control` for the end of the history ([Anthropic middleware](https://docs.langchain.com/oss/python/integrations/middleware/anthropic)) | **Not done** | → item 1 (one model argument does the same) |

Useful parts of `langchain-core` work outside `create_agent` and are already installed (`langchain-core` 1.8.0):

- `count_tokens_approximately` and `trim_messages` ([reference](https://reference.langchain.com/python/langchain-core/messages/utils/count_tokens_approximately), [trim](https://reference.langchain.com/python/langchain-core/messages/utils/trim_messages)).
- Model **profiles** with `max_input_tokens` (≥ 1.1, marked **beta**, built from models.dev, and any field may be missing) ([models](https://docs.langchain.com/oss/python/langchain/models), [ModelProfile](https://reference.langchain.com/python/langchain-core/language_models/model_profile/ModelProfile/max_input_tokens)).
- `langchain_core.decisions` (`BaseDecisionModel`), new in 1.5 ([changelog](https://docs.langchain.com/oss/python/releases/changelog)).

**Multi-agent guidance.** LangChain now teaches five patterns: Subagents, Handoffs, Skills, Router and Custom workflow ([multi-agent](https://docs.langchain.com/oss/python/langchain/multi-agent)). The `langgraph-supervisor` repo was **archived on 2026-09-20**, and its README recommends building the supervisor directly from tools instead ([GitHub](https://github.com/langchain-ai/langgraph-supervisor-py)). `langgraph-swarm` is MIT and not archived, but it adds nothing we lack ([GitHub](https://github.com/langchain-ai/langgraph-swarm-py)). Our handoffs (ADR 0014) are already the "supervisor via tools" pattern, with durability on top.

---

## 3. LangGraph features we don't use yet

We're on `langgraph` 1.2.20. LangGraph 1.2.0 (2026-05-12) added per-node timeouts, node error handlers, graceful shutdown with `RunControl`, `DeltaChannel` (**beta**) and **beta** v3 event streaming ([changelog](https://docs.langchain.com/oss/python/releases/changelog)).

| Feature | What it gives | Fit for BotDesk |
|---|---|---|
| **Per-node timeouts** (`add_node(..., timeout=TimeoutPolicy(run_timeout, idle_timeout))`, async nodes only; `NodeTimeoutError`) ([fault tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)) | A hard cap, plus an idle cap that resets on progress | Good. An idle timeout on `call_model` catches a stream that stalls. It works with `maxMinutes` and doesn't replace it. |
| **`RetryPolicy`** (`max_attempts=3`, backoff, `retry_on`) | Retries a node | Only for nodes that are pure or safe to run twice: `load_context`, `recall`, `find_tools`, `read_skill`. **Never** `execute_tool` or `hand_off`. Not `call_model` either: a retry after text has streamed would show it twice, which the backup model logic already avoids. |
| **`error_handler`** per node, and `set_node_defaults` | After retries, update state or `Command(goto=...)` | A clean failure path instead of exceptions bubbling up to the runner |
| **`RunControl.request_drain()`** → `GraphDrained` | Finish the current step, save a checkpoint, stop as *paused* | Better worker shutdown than "5 s, then abort and replay the step". Fewer model calls repeated after a deploy. |
| **`interrupt(..., response_schema=...)`** (≥ 1.2.12), `Interrupt.id` ([interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)) | Checks resume values before they are saved | Small hardening for `approval_gate` and `wait_for_tasks` |
| **`DeltaChannel`** **(beta)** ([checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)) | Saves only what a message list added at each step | Smaller checkpoints. Our *Not yet* list has "trimming old checkpoints". Wait until it's out of beta. |
| **Time travel**: `get_state_history`, replay or fork from a checkpoint, `update_state` ([checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)) | Re-run from an earlier step | Debugging, and maybe a later "retry from this step" button. A replay re-runs nodes after the checkpoint, tool calls included, so it must go through `tool_executions` idempotency. |
| **`EncryptedSerializer`** ([checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)) | AES-encrypts checkpoints at rest | Worth an ADR: checkpoints hold tool results such as email text |
| **Store** (`BaseStore`, `PostgresStore`, semantic search via `index={embed, dims, fields}`, `runtime.store`) ([stores](https://docs.langchain.com/oss/python/langgraph/stores)) | Memory across threads | See [agent-memory.md](agent-memory.md). We use mem0. A Store would also suit helper scratch files (Deep Agents' `StoreBackend`). |
| **`Send`** (map-reduce: one node run per item, worked out at run time) ([graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)) | Parallel branches inside one graph | Inside one run, "reads together" already covers parallel reads. Parallel helpers fit better as child runs (item 3), which keeps one pipeline and gives each its own budget, stop and approvals. |
| **Subgraphs** (as a node, or called from a node; checkpointer per call, per thread or none) ([subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs)) | Reuse a graph inside another | Not needed now. Child runs give stronger isolation (their own run row, events and Stop). |
| **Functional API** (`@entrypoint`, `@task`) ([functional API](https://docs.langchain.com/oss/python/langgraph/functional-api)) | Checkpointed plain Python | The docs aim it at bringing existing code onto Agent Server. Our Graph API is the default they recommend. No change. |
| **Streaming modes** (`values`, `updates`, `messages`, `custom`, `checkpoints`, `tasks`, `debug`; `version="v2"`; v3 `stream_events`) ([streaming](https://docs.langchain.com/oss/python/langgraph/streaming)) | Built-in streams | Our own reporter sends SSE events that survive restarts. Keep it. |
| **Node caching** (`CachePolicy`) ([graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)) | Caches node results by input | Never for nodes with side effects. Little use. |
| **Agent Server / self-hosting** | LangSmith Agent Server: the standalone container needs Postgres + Redis. The docs say **self-hosted deployments require an Enterprise plan** and a licence key ([self-hosted](https://docs.langchain.com/langsmith/deploy-to-self-hosted-overview)) | **No.** It conflicts with "free and open source" (ADR 0008). [Aegra](https://github.com/aegra/aegra) (Apache-2.0) is an open Agent Protocol server, but BotDesk already has its own API, job queue and SSE. |

---

## 4. Other SDKs: ideas or options

| SDK | Licence, version | Replace our graph? | Most useful idea for us |
|---|---|---|---|
| **OpenAI Agents SDK** | MIT, **0.26.2** (2026-12-01), still 0.x ([PyPI](https://pypi.org/project/openai-agents/)) | No | Tool **input/output guardrails**, including checks that run *before* the approval card. Handoff **input filters**. Sticky approvals |
| **Claude Agent SDK** | The repo shows MIT, but the docs say use is governed by **Anthropic's Commercial Terms**. It bundles and runs the Claude Code binary, and it's Claude-only ([overview](https://code.claude.com/docs/en/agent-sdk/overview), [GitHub](https://github.com/anthropics/claude-agent-sdk-python)) | No, and **not as a dependency** (licence, proprietary binary, one provider) | Hooks, subagents with their own tools and effort, `max_budget_usd` that covers subagents, compaction rules |
| **Google ADK** | Apache-2.0, **2.15.1** (2026-11-25) ([PyPI](https://pypi.org/project/google-adk/)) | No | `require_confirmation` as a callable (ask depending on the arguments). Before/after model and tool callbacks. `adk eval` |
| **Microsoft Agent Framework** | MIT, **1.26.0** (2026-11-12), Production/Stable ([PyPI](https://pypi.org/project/agent-framework/)). **AutoGen is archived**, and new users are sent here ([AutoGen](https://github.com/microsoft/autogen)) | No | Graph workflows with checkpoints, HITL and time travel, the same ideas as LangGraph. OpenTelemetry built in |
| **CrewAI** | MIT, **1.15.48** (2026-12-02) ([PyPI](https://pypi.org/project/crewai/)). Collects anonymous telemetry; opt out with `OTEL_SDK_DISABLED=true` ([GitHub](https://github.com/crewAIInc/crewAI)) | No | Not much. Our team model (bots, handoffs, approvals) is already richer |
| **Pydantic AI** | MIT, **2.78.0** (2026-12-02), Production/Stable ([PyPI](https://pypi.org/project/pydantic-ai/)) | No | **Deferred tools** are the closest match to our approvals. **Pydantic Evals** for trajectories |
| **smolagents** | Apache-2.0 ([GitHub](https://github.com/huggingface/smolagents)), **1.26.0** (2026-05-29, no release since) ([PyPI](https://pypi.org/project/smolagents/)) | No | None safe. `CodeAgent` writes Python that calls tools, which goes around a per-call policy. The README warns that its local executor is not a security boundary |

### OpenAI Agents SDK

- **Guardrails** ([guardrails](https://openai.github.io/openai-agents-python/guardrails/)). Input guardrails run on the first agent only; output guardrails on the last. Tool guardrails (`tool_input_guardrails` and `tool_output_guardrails`) run on every call of a function tool. `ToolExecutionConfig(pre_approval_tool_input_guardrails=True)` runs the input check **before** the approval interruption and again after. *For us:* a per-tool argument check in `prepare_call` before an approval card exists. We already do this for Gmail's args models. It could become a general SDK hook (`ToolSpec.check_args`) so plugins can refuse bad calls before a person is asked.
- **Handoffs** ([handoffs](https://openai.github.io/openai-agents-python/handoffs/)) are tools named `transfer_to_<agent>`. `input_filter` chooses what history the receiving agent sees. `is_enabled` switches a handoff on or off at run time (it can't see the arguments). Nested handoff history is **beta**. *For us:* our child runs get only the task text and context, which is already an input filter by design.
- **Human in the loop** ([HITL](https://openai.github.io/openai-agents-python/human_in_the_loop/)). `needs_approval` (a bool or a function) produces `result.interruptions`, and `RunState.to_json()` stores them to resume later. The docs warn that approval doesn't make a call exactly-once: use idempotency keys and reconcile after a crash. That is our `tool_executions` design.
- **Sessions** ([sessions](https://openai.github.io/openai-agents-python/sessions/)) include SQLAlchemy and Redis. `OpenAIResponsesCompactionSession` compacts history through the Responses API, so it's OpenAI-only.
- **Tracing goes to OpenAI by default.** Switch it off with `OPENAI_AGENTS_DISABLE_TRACING=1`. It's unavailable under Zero Data Retention ([tracing](https://openai.github.io/openai-agents-python/tracing/)). That alone rules it out as our runtime, since users bring keys for many providers.

### Claude Agent SDK

These are ideas only ([agent loop](https://code.claude.com/docs/en/agent-sdk/agent-loop), [hooks](https://code.claude.com/docs/en/agent-sdk/hooks)):

- **Hooks:** `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `Stop`, `SubagentStart`/`SubagentStop`, `PreCompact`. A `PreToolUse` hook can deny a call. Our nodes already are these hooks. The useful extra is **`PreCompact`**: keep the full transcript before summarizing. Our state already keeps everything.
- **Subagents** get their own `tools` and `effort`. `max_budget_usd` covers subagents, and once spend reaches it, starting another subagent fails. *For us:* a helper's spend must count against the parent run's budget (item 3).
- **Compaction:** automatic near the context limit. It emits a `compact_boundary` event. Instructions in CLAUDE.md say what to keep, because CLAUDE.md is sent again on every request. *For us:* rules belong in the system prompt, which compaction never touches. A summary should be visible as an event (item 5).
- **Parallel tools:** read-only tools (`readOnlyHint`) run at the same time; others run one by one. That's our "reads together", except we decide by *our* risk class, never by the tool's own hint. Keep it that way.
- **Permission modes** include `plan` (explore and plan first) and `auto` (a classifier reviews actions). Both are ideas for items 9 and 10.
- Branding rule if we ever use the SDK: don't call the product "Claude Code" ([overview](https://code.claude.com/docs/en/agent-sdk/overview)).

### Google ADK

- `FunctionTool(require_confirmation=True | callable)` and `tool_context.request_confirmation(hint, payload)`. The confirmation comes back as an `adk_request_confirmation` function response. It is **not supported with `DatabaseSessionService` or `VertexAiSessionService`**, and it is **experimental** in the TypeScript, Go and Kotlin SDKs ([confirmation](https://adk.dev/tools-custom/confirmation)). So its approvals are less durable than ours.
- Callbacks: `before_model_callback` can return a response and skip the model. There are also before/after agent and tool callbacks ([callbacks](https://adk.dev/callbacks/types-of-callbacks/)).
- ADK 2.0 has a graph "Workflow Runtime" with fan-out/fan-in, loops and retry ([GitHub](https://github.com/google/adk-python)).
- *For us:* "ask only when the arguments call for it" (an amount over X, a recipient outside the company) is a good idea. It would be a **stricter-only** rule per tool (item 7).

### Microsoft Agent Framework

Graph workflows with checkpoints, streaming, human in the loop and time travel, plus a middleware system and OpenTelemetry. Python and .NET ([GitHub](https://github.com/microsoft/agent-framework)). It's the successor to AutoGen, which is archived ([AutoGen](https://github.com/microsoft/autogen)). *For us:* nothing LangGraph doesn't already give us. OpenTelemetry export could one day let organizations send traces to an open-source backend instead of LangSmith (ADR 0023).

### Pydantic AI

`requires_approval=True` or raising `ApprovalRequired` (approval depending on the arguments) ends the run with `DeferredToolRequests`. You resume with `DeferredToolResults`: `ToolApproved(override_args=...)` or `ToolDenied(message)`. `CallDeferred` lets a tool run somewhere else and report back later ([deferred tools](https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/)). It's the closest design to ours (edit on approve, a message on deny, external execution). Durable execution comes through Temporal, DBOS or Prefect, and **Pydantic Evals** grades outputs and tool-call trajectories ([GitHub](https://github.com/pydantic/pydantic-ai)). *For us:* Pydantic Evals or agentevals for item 8.

---

## 5. Prompt caching and context engineering

### 5.1 What each provider does, and what BotDesk must do

| Provider (how we call it) | How caching works | What BotDesk does now | What to change |
|---|---|---|---|
| **Anthropic** (`ChatAnthropic`) | **Only when asked.** Either a top-level `"cache_control": {"type": "ephemeral"}` (automatic: the breakpoint goes on the last cacheable block and moves forward) or up to 4 explicit breakpoints. Prefix order is `tools → system → messages`. TTL 5 min (writes 1.25×) or `"ttl": "1h"` (writes 2×). Reads 0.1×, or 0.05× on Opus/Sonnet 5.5. Minimum 512–4,096 tokens by model. Changing tool definitions busts everything; changing `tool_choice` or images busts the messages ([Anthropic](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)) | Keeps tools and system prompt stable, but **never sends `cache_control`**, so nothing is cached | Bind `cache_control={"type": "ephemeral"}` on the model. `langchain-anthropic` ≥ 1.4.0 supports it and applies it to the last eligible block ([LangChain Anthropic](https://docs.langchain.com/oss/python/integrations/chat/anthropic); checked in the installed 1.7.10 source) |
| **OpenAI** (`ChatOpenAI`) | **Automatic** from 1,024 tokens. `prompt_cache_key` helps routing. Retention `in_memory` or `24h` on older models; `prompt_cache_options.ttl` `30m`/`12h` on GPT-5.6+, where writes cost 1.25×. Reads 0.1× (0.05× on some GPT-6.x). Put static content first and append; don't rewrite earlier turns ([OpenAI](https://developers.openai.com/api/docs/guides/prompt-caching)) | Gets it already | Send `prompt_cache_key` = the bot id (per org). Record cached tokens |
| **Gemini** (`ChatOpenAI` on Google's OpenAI-compatible endpoint) | **Implicit** caching on 2.5 and newer: 4,096-token minimum on Gemini 3/4 (2,048 on 2.5), 90–95 % discount, no storage fee, best effort up to 24 h. Explicit caches exist on Gemini 2.5/3 but not Gemini 4 ([Google](https://aistudio.google.com/docs/caching)) | Probably gets it. The docs don't say whether implicit caching applies through the OpenAI-compatible endpoint | Check `cached_tokens` in real usage before relying on it |
| **Groq** | **Automatic** on `openai/gpt-oss-20b`, `-120b` and `-safeguard-20b`. 50 % off cached input. Prefix 128–1,024 tokens. Expires after 2 h unused ([Groq](https://console.groq.com/docs/prompt-caching)) | Gets it on those models | Record cached tokens |
| **OpenRouter** | Automatic for OpenAI, DeepSeek, Gemini 2.5+, Groq (Kimi K2) and Grok. **Anthropic needs `cache_control`**, either top-level or per block. Requests stick to one provider for 60 min of inactivity so the cache is reused ([OpenRouter](https://openrouter.ai/docs/guides/best-practices/prompt-caching)) | Claude via OpenRouter isn't cached | For `anthropic/*` models, send a top-level `cache_control` in the request body (needs a test) |
| **Custom OpenAI-compatible** (vLLM, Ollama…) | Up to the server | — | Nothing |

**Cost tracking must follow.** LangChain reports cache use in `usage_metadata["input_token_details"]` (`cache_read`, `cache_creation`, `ephemeral_5m_input_tokens`, `ephemeral_1h_input_tokens`) ([LangChain Anthropic](https://docs.langchain.com/oss/python/integrations/chat/anthropic)). For Anthropic, its `input_tokens` is the **total** including cached tokens (checked in the installed `langchain_anthropic` source). Our `pricing.cost_usd` charges every input token at the full rate. With caching on, recorded spend would be several times too high on long runs, and budgets would stop runs early. Fix it in the same slice: store `cache_read_tokens` and `cache_write_tokens` on `usage_records`, and price each at the provider's multiplier.

**Keep the prefix stable.** Most of this is already done:

- Tools first and in a fixed order ([ADR 0024](../adr/0024-on-demand-tools.md)).
- The plugin list in the system prompt stays the same at every step.
- Compaction is cache-friendly (`compaction.py`).
- Memories and the chat summary sit at the end of the system prompt (`prompt.py`), so a new run's changed memories only invalidate from there on. Within a run they stay fixed, so each step reads the previous step's cache.

Two cautions:

- Anything that changes the **tool list** busts the whole cache. New found tools join at the end, which is good. But a tool switched off mid-run, or the 61st tool pushing out an old found one, changes the list.
- Don't put the current time or other per-step data in the system prompt.

### 5.2 Anthropic's guidance, and how BotDesk scores

| Guidance | Source | BotDesk |
|---|---|---|
| Context is a finite "attention budget", and recall degrades as it fills ("context rot"). Aim for the smallest set of high-signal tokens | [Context engineering, 2025-09-29](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) | Budgets are in characters and fixed for every model → item 2 |
| Just-in-time retrieval: keep light references and load data with tools | same | `find_tools`, `read_skill`, recall. Missing: re-reading a cut result → item 4 |
| Long-horizon methods: compaction, tool-result clearing, structured notes, sub-agents with clean contexts | same | Clearing: yes. Notes: plan only. Compaction inside a run: no. Sub-agents: other bots only → items 3, 5 |
| Start simple. Workflows vs agents. Prefer raw APIs or understand the framework's code | [Building effective agents, 2024-12-19](https://www.anthropic.com/engineering/building-effective-agents) | Our hand-built graph follows this |
| Few, well-named, namespaced tools. Token-efficient answers with pagination, filtering and truncation. Claude Code caps a tool answer at 25,000 tokens by default. Errors should say how to fix the call | [Writing tools for agents, 2025-09-11](https://www.anthropic.com/engineering/writing-tools-for-agents) | `plugin.tool` names and `fit()` at 12,000 chars. Pagination is up to each plugin → put it in the plugin SDK guide |
| Multi-agent research: a lead plus parallel sub-agents did 90.2 % better on Anthropic's research eval. Multi-agent uses about 15× the tokens of chat. Parallelism cut research time by up to 90 %. Worth it for parallel, high-value work, not for tightly coupled work like most coding. Evals can start with about 20 cases and an LLM judge with a rubric | [Multi-agent research system, 2025-06-13](https://www.anthropic.com/engineering/multi-agent-research-system) | → items 3 and 8 |
| Server-side context tools: `clear_tool_uses_20250919` and `clear_thinking_20251015` (**beta**, header `context-management-2025-06-27`); server-side **compaction** (**beta**). Anthropic recommends compaction on demand | [Context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing), [Compaction](https://platform.claude.com/docs/en/build-with-claude/compaction) | Claude-only. Our own version works for every provider. Keep these as an option for Claude bots later |

### 5.3 Token-aware budgets

Our thresholds are fixed numbers of characters: `MAX_RESULT_CHARS` 100,000, `RESULT_CHARS` 12,000, `CUT_TO` 600, and summary limits. That is roughly 25k tokens whatever the model. It is far too much for Groq's free tier, which allows about 8,000 tokens a minute, and far too little for a model with a 1M-token window. We already know most windows: the model catalog reads Anthropic's `max_input_tokens`, OpenRouter's `context_length` and Groq's `context_window` (backend guide, *Models and keys*). LangChain model profiles are a fallback, though **beta** ([models](https://docs.langchain.com/oss/python/langchain/models)). The most exact count is free: the previous step's `usage_metadata.input_tokens`, plus an estimate for the messages added since (`count_tokens_approximately`).

---

## 6. Ranked: the 10 best things for BotDesk to adopt

Effort: **S** = one slice (a day or two), **M** = a few slices, **L** = a project. Safety risk is the risk to the one-pipeline approval model *after* the guard in the last column.

| # | What | What it gives the bots | Effort | Safety risk | Library or pattern | Guard |
|---|---|---|---|---|---|---|
| 1 | **Prompt caching on, cached tokens priced** | Much cheaper and faster steps on long runs and big toolsets (Writer's 90k tokens of tool definitions in ADR 0024 would be read at 0.1×) | S | None | **Library feature**: `ChatAnthropic` `cache_control` kwarg, OpenAI `prompt_cache_key`. No new dependency | Cost recorded per cache read/write, so budgets stay right |
| 2 | **Token-aware context budgets + retry on overflow** | Fewer "request too large" failures on small models. Big-window models keep more. Quality holds as runs grow | S–M | None | Pattern (Deep Agents' 85 % trigger, `ContextOverflowError` retry). Helpers from `langchain-core` | Only *what's sent* changes. State, taint and `<untrusted-content>` labels stay as they are |
| 3 | **Helpers: sub-agents of the same bot**, as child runs, optionally parallel | Clean context per sub-task. Research in parallel. The parent's context grows by a summary, not a transcript | M–L | Low | Pattern (Deep Agents `task`, Claude Agent SDK subagents), built on ADR 0014 machinery | A helper is a child run, so policy, taint both ways, the level cap, hop limit, task caps and budgets all apply. Read-only tools by default |
| 4 | **Offloaded results the bot can re-read** (`read_result`) | Nothing lost to the 600-char cut. The bot can page or search a long page, email or log | S–M | None | Pattern (Deep Agents offload + `read_file`/`grep`) | Answered in-graph like `find_tools`: no side effect, reads only this run's own results, keeps `<untrusted-content>` |
| 5 | **Summarization inside a run** | Runs of 50 or more steps stay coherent and affordable | M | Low | Pattern (`SummarizationMiddleware`, Claude Code compaction) | Summary is tainted if the run is. Denials and approvals are copied from the database, not written by the model. State keeps everything |
| 6 | **LangGraph 1.2 fault tolerance**: idle timeouts, retries on safe nodes, error handlers, `RunControl` drain, `response_schema` on interrupts | Fewer stuck or failed runs. Clean pauses on deploy. Fewer repeated model calls | S–M | None | **Library** (already installed) | Never retry `execute_tool`, `hand_off` or `call_model`. Compile-time options, no node renames (ADR 0004 §8) |
| 7 | **Per-tool and per-risk call limits, and conditional asks** | A bot that loops can't send 40 emails. "Ask if the amount is over $X" | S | Negative (adds safety) | Pattern (`ToolCallLimitMiddleware`, ADK's callable `require_confirmation`) | Stricter only: a limit or rule can turn *auto* into *ask* or *deny*, never loosen |
| 8 | **Stronger evals**: trajectory matching, a rubric LLM judge, emulated plugin tools | Catch regressions from items 1–5. Test real plugins without real accounts | S–M | None | **Library** [agentevals](https://github.com/langchain-ai/agentevals) (MIT, no LangSmith needed) or Pydantic Evals (MIT); emulator as a pattern | Emulated tools exist only in `evals/`, never in production |
| 9 | **A stricter-only risk classifier** (a "second look") | Catches a risky *auto* call that the static policy can't see (for example an odd recipient after reading outside text) | M | Low, **if** it can only escalate | Pattern (`AutoModeMiddleware` **beta**, Claude Code `auto` mode) | Only *auto → ask*, never *ask → auto*. Fails closed to *ask*. Uses the organization's key. Shown in the decision trace |
| 10 | **Model routing and effort per step** | A cheap model for helpers, summaries and simple turns; the bot's model for hard steps | M | None (policy doesn't depend on the model) | Pattern (`ModelRouterMiddleware` **beta**, Claude Agent SDK `effort`) | Same pipeline. Usage priced per model as today |

### Notes on each

1. **Caching.**
   - In `model_providers/anthropic.py`, bind `cache_control={"type": "ephemeral"}`. Use `"ttl": "1h"` for routines that pause for approvals, since a 5-minute cache would expire while a person decides.
   - For OpenRouter's `anthropic/*` models, send the top-level `cache_control` through `extra_body` (test first).
   - Set OpenAI's `prompt_cache_key` to a value derived from org + bot.
   - Add cached read and write tokens to `usage_records` and `pricing.cost_usd`.
   - Add an eval or test that checks `cache_read > 0` on step 2 of a run.
   - The pricing table's note "no caching or batch discounts" changes.
2. **Token budgets.**
   - Change `compaction.MAX_RESULT_CHARS` and `tool_pipeline.RESULT_CHARS` to fractions of the model's input window.
   - Use the catalog's context size, else the LangChain profile, else today's numbers.
   - Measure with the previous step's reported input tokens.
   - On a provider "context too long" error (today a 400/413 fails the run), compact harder and retry **once** before failing, as Deep Agents does.
3. **Helpers** (needs an ADR; it changes ADR 0014's "isn't the run's own bot" rule):
   - A core tool, `team.helper` (name to settle in GLOSSARY), starts a child run of **the same bot**. It gets the task text only and a narrower toolset: `read` tools, `update_plan`, `find_tools` and `read_skill` by default, with more only if the bot's settings allow.
   - Everything from `task_service` applies unchanged: hop + 1, `HANDOFF_MAX_TASKS_PER_RUN`, the org's open-task cap, deadline, Stop cascade, taint up and down, level capped at the parent's, no memories saved, and results back as `<task-results>` data.
   - **Parallel** helpers need children to stop queueing behind the chat lock: a hidden child thread per helper, with a cap (2–3, given the slow machine).
   - Spend counts toward the parent run's bot budget, like the Claude Agent SDK's `max_budget_usd` covering subagents.
   - The Anthropic numbers (about 15× tokens, up to 90 % faster on parallel research) say: offer helpers for research-style work and say so in the prompt, not for every message.
4. **Re-read.**
   - The run's state already keeps every result whole (`compaction.py`).
   - Add `read_result(call_id, from, to)` and `search_result(call_id, query)`, answered by their own graph node like `find_tools`. They need no approval, have no `tool_executions` row and are free steps.
   - The cut note says how to read more, as Anthropic advises for truncation.
   - What comes back keeps its `<untrusted-content>` wrapper. The run was already tainted by that result, so no new path opens.
   - Later, helpers could write notes to Files (`botdesk/<handle>/`) through the normal policy.
5. **Summarization inside a run.**
   - When the prompt passes, say, 60 % of the window after cutting results, summarize the older turns with the run's model (or the item 10 cheap model). Keep the latest N tool pairs whole. Keep the full state.
   - Guards:
     - If the run is tainted, the summary goes inside `<untrusted-content>` and never into the system prompt.
     - Decided approvals, denials and "outcome unknown" calls are listed **from `tool_executions`**, not from the model's summary. This keeps evals like *respects-a-no* passing.
     - A `run_compacted` event shows it, like Claude Code's `compact_boundary`.
6. **LangGraph 1.2.**
   - `call_model`: idle timeout of about 60–90 s, which also covers non-streaming providers.
   - `RetryPolicy` on `load_context`, `recall`, `find_tools` and `read_skill`.
   - `error_handler` → a node that ends the run with a clear message.
   - The worker shutdown in `jobs` calls `RunControl.request_drain()`. A `GraphDrained` run is re-deferred, not counted as failed.
   - Add `response_schema` to the two `interrupt()` calls.
7. **Limits.**
   - Per-bot settings: maximum `external-send` calls per run (default maybe 5), maximum tool calls per run, maximum calls per tool.
   - Past the limit, the call becomes *ask* (with "this bot already sent 5 emails in this run" on the card) or is refused for Read-only bots.
   - Plugins can declare a `needs_approval_when(args)` predicate that can only raise the decision to *ask*.
8. **Evals.**
   - Add trajectory checks (subset/superset of expected tool calls) and a rubric judge for answer quality.
   - Add cases for caching hit rate, long runs (item 5), helpers (item 3) and re-read (item 4).
   - The emulated-tool idea (`LLMToolEmulator`) lets an eval drive the Gmail or MCP flows with made-up results.
9. **Classifier.** Use the organization's key and a small model. Only on calls the policy already set to *auto* at `write-internal` and above, under Autonomous. Its verdict goes into `decision_trace`. Decide on it **after** item 8 can measure its false positives.
10. **Routing.** Start with one setting per bot, a "fast model" for helpers and summaries. A full per-step router is beta upstream and can wait.

**Also considered, not in the top 10:**

- `PIIMiddleware`-style redaction for traces and memories.
- Server-side tool search for Claude and OpenAI (`ProviderToolSearchMiddleware`; ADR 0024 already leaves room).
- `DeltaChannel` (beta) to shrink checkpoints.
- `EncryptedSerializer` for checkpoints (needs an ADR).
- A Claude-Code-style **plan mode**: a person approves a long job's plan, and each action still meets the policy.
- Anthropic's server-side context editing and compaction (beta, Claude-only).

---

## Recommendation for BotDesk

1. **Keep the hand-built LangGraph graph as the one runtime.** Don't adopt `create_agent`, `create_deep_agent`, the OpenAI Agents SDK, ADK, Agent Framework, CrewAI, Pydantic AI or smolagents as the agent loop. Each brings its own tool executor and its own, weaker approval model. The Claude Agent SDK also fails our licence rule (Commercial Terms, proprietary binary) and our any-provider rule. LangSmith's self-hosted Agent Server needs an Enterprise licence.
2. **Build in this order:**
   - **Now (S):** item 1 (caching + pricing) and item 6 (LangGraph 1.2 options), which use features we already have installed.
   - **Next (S–M):** items 2 and 4 (token budgets, re-read), which change only what's sent to the model.
   - **Then:** item 7 (limits) and item 8 (evals), so items 3 and 5 can be measured.
   - **Then (M–L, each with an ADR):** item 3 (helpers, parallel) and item 5 (summarization inside a run).
   - **Last:** items 9 and 10.
3. **One rule for every borrowed idea:** a new capability either has **no side effects** (answered in-graph, like `find_tools`), or it **goes through `prepare_call`**. Anything that changes a decision may only make it **stricter**.
4. **New ADRs needed:**
   - Helpers (amends ADR 0014's self-handoff refusal and the one-run-per-chat rule for hidden child threads)
   - Summarization inside a run
   - Per-tool limits and conditional asks
   - Prompt caching and cached-token pricing (small)
   - Optionally, encrypted checkpoints

## Open questions to check before building

- Does Gemini's implicit caching apply through the OpenAI-compatible endpoint we use? (The Google docs don't say; measure `cached_tokens`.)
- Does OpenRouter accept a top-level `cache_control` for `anthropic/*` models through `ChatOpenAI`'s `extra_body`? (OpenRouter documents top-level `cache_control` for Anthropic; test it.)
- Are LangChain model profiles present for our providers' model ids (Groq, OpenRouter slugs, custom servers)? They're beta, and any field may be missing, so fall back to the catalog.
- Helpers in parallel: how many concurrent child runs the job queue and a 4-core, 8 GB machine can take; start at 2.

## Sources

**Deep Agents:**

- [github.com/langchain-ai/deepagents](https://github.com/langchain-ai/deepagents)
- [pypi.org/project/deepagents](https://pypi.org/project/deepagents/)
- [overview](https://docs.langchain.com/oss/python/deepagents/overview)
- [harness](https://docs.langchain.com/oss/python/deepagents/harness)
- [subagents](https://docs.langchain.com/oss/python/deepagents/subagents)
- [async subagents](https://docs.langchain.com/oss/python/deepagents/async-subagents)
- [human in the loop](https://docs.langchain.com/oss/python/deepagents/human-in-the-loop)
- [backends](https://docs.langchain.com/oss/python/deepagents/backends)
- [context engineering](https://docs.langchain.com/oss/python/deepagents/context-engineering)
- [customization](https://docs.langchain.com/oss/python/deepagents/customization)
- [comparison](https://docs.langchain.com/oss/python/deepagents/comparison)
- [create_deep_agent reference](https://reference.langchain.com/python/deepagents/graph/create_deep_agent)

**LangChain:**

- [built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- [custom middleware](https://docs.langchain.com/oss/python/langchain/middleware/custom)
- [human in the loop](https://docs.langchain.com/oss/python/langchain/human-in-the-loop)
- [Anthropic middleware](https://docs.langchain.com/oss/python/integrations/middleware/anthropic)
- [ChatAnthropic](https://docs.langchain.com/oss/python/integrations/chat/anthropic)
- [changelog](https://docs.langchain.com/oss/python/releases/changelog)
- [multi-agent](https://docs.langchain.com/oss/python/langchain/multi-agent)
- [models (profiles)](https://docs.langchain.com/oss/python/langchain/models)
- [ModelProfile.max_input_tokens](https://reference.langchain.com/python/langchain-core/language_models/model_profile/ModelProfile/max_input_tokens)
- [AutoModeMiddleware](https://reference.langchain.com/python/langchain/agents/middleware/auto_mode/AutoModeMiddleware)
- [count_tokens_approximately](https://reference.langchain.com/python/langchain-core/messages/utils/count_tokens_approximately)
- [trim_messages](https://reference.langchain.com/python/langchain-core/messages/utils/trim_messages)
- [langgraph-supervisor-py](https://github.com/langchain-ai/langgraph-supervisor-py)
- [langgraph-swarm-py](https://github.com/langchain-ai/langgraph-swarm-py)
- [langgraph-bigtool](https://github.com/langchain-ai/langgraph-bigtool)
- [agentevals](https://github.com/langchain-ai/agentevals)

**LangGraph:**

- [checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)
- [persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [stores](https://docs.langchain.com/oss/python/langgraph/stores)
- [fault tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)
- [interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [streaming](https://docs.langchain.com/oss/python/langgraph/streaming)
- [graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)
- [subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs)
- [functional API](https://docs.langchain.com/oss/python/langgraph/functional-api)
- [LangSmith self-hosted overview](https://docs.langchain.com/langsmith/deploy-to-self-hosted-overview)
- [Aegra](https://github.com/aegra/aegra)

**OpenAI Agents SDK:**

- [GitHub](https://github.com/openai/openai-agents-python)
- [PyPI](https://pypi.org/project/openai-agents/)
- [guardrails](https://openai.github.io/openai-agents-python/guardrails/)
- [handoffs](https://openai.github.io/openai-agents-python/handoffs/)
- [human in the loop](https://openai.github.io/openai-agents-python/human_in_the_loop/)
- [sessions](https://openai.github.io/openai-agents-python/sessions/)
- [tracing](https://openai.github.io/openai-agents-python/tracing/)

**Claude Agent SDK:**

- [overview](https://code.claude.com/docs/en/agent-sdk/overview)
- [agent loop](https://code.claude.com/docs/en/agent-sdk/agent-loop)
- [hooks](https://code.claude.com/docs/en/agent-sdk/hooks)
- [GitHub](https://github.com/anthropics/claude-agent-sdk-python)

**Google ADK:**

- [GitHub](https://github.com/google/adk-python)
- [PyPI](https://pypi.org/project/google-adk/)
- [action confirmations](https://adk.dev/tools-custom/confirmation)
- [callbacks](https://adk.dev/callbacks/types-of-callbacks/)

**Microsoft Agent Framework and AutoGen:**

- [Agent Framework on GitHub](https://github.com/microsoft/agent-framework)
- [Agent Framework on PyPI](https://pypi.org/project/agent-framework/)
- [AutoGen](https://github.com/microsoft/autogen)

**CrewAI:**

- [GitHub](https://github.com/crewAIInc/crewAI)
- [PyPI](https://pypi.org/project/crewai/)

**Pydantic AI:**

- [GitHub](https://github.com/pydantic/pydantic-ai)
- [PyPI](https://pypi.org/project/pydantic-ai/)
- [deferred tools](https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/)

**smolagents:**

- [GitHub](https://github.com/huggingface/smolagents)
- [PyPI](https://pypi.org/project/smolagents/)

**Prompt caching:**

- [Anthropic](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- [OpenAI](https://developers.openai.com/api/docs/guides/prompt-caching)
- [Google Gemini](https://aistudio.google.com/docs/caching)
- [Groq](https://console.groq.com/docs/prompt-caching)
- [OpenRouter](https://openrouter.ai/docs/guides/best-practices/prompt-caching)

**Anthropic context features:**

- [context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing)
- [compaction](https://platform.claude.com/docs/en/build-with-claude/compaction)

**Anthropic engineering:**

- [Effective context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
- [Writing tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents)
- [Multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)

**BotDesk code checked:**

- `apps/api/src/runtime/graph/build.py`
- `runtime/compaction.py`
- `runtime/prompt.py`
- `runtime/runner.py` (`durability="sync"`, `version="v2"`)
- `model_providers/anthropic*.py`
- installed `langchain_anthropic` 1.7.10 (`cache_control` kwarg, `_create_usage_metadata`)
- `langchain_core` 1.8.0 (`decisions/`, `count_tokens_approximately`, `ModelProfile`)
- `uv.lock`
