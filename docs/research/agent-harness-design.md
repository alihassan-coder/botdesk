# Agent harness design: how strong open harnesses keep features isolated, and what BotDesk should copy

> Researched 2026-12-03 from primary sources: source code read on GitHub at the commits below (never cloned), official docs, and the package source installed in `apps/api/.venv`.
> Scope: BotDesk's run graph (`apps/api/src/runtime/graph/`) and the runtime modules around it. Frameworks, LangGraph options and prompt caching are covered in [agent-frameworks-and-built-ins.md](agent-frameworks-and-built-ins.md); the combined plan is in [agent-next-level-plan.md](agent-next-level-plan.md). This note doesn't repeat them. It answers a different question: **how should the harness be shaped, so that each new capability plugs in at one place instead of rippling through the graph?**

**Commits and versions read**

| Harness | Where it lives now | Licence | Read at |
|---|---|---|---|
| OpenCode | [anomalyco/opencode](https://github.com/anomalyco/opencode) (`sst/opencode` redirects here), branch `dev` | MIT | `f1b673ca8211` |
| Codex CLI | [openai/codex](https://github.com/openai/codex), `codex-rs/` | Apache-2.0 | `ec746e0366ab` |
| Goose | [aaif-goose/goose](https://github.com/aaif-goose/goose) (`block/goose` redirects here) | Apache-2.0 | `52b3d71647a1` |
| OpenHands Software Agent SDK | [OpenHands/software-agent-sdk](https://github.com/OpenHands/software-agent-sdk) | MIT | `b9b1aa1edded` |
| pi (was pi-mono) | [earendil-works/pi](https://github.com/earendil-works/pi) (`badlogic/pi-mono` redirects here) | MIT | `76b7abc24bce` |
| Claude Code, Claude Agent SDK | Public docs only ([code.claude.com/docs](https://code.claude.com/docs/en/hooks)) | Proprietary (docs only) | 2026-12-03 |
| LangGraph, langchain-core, langchain | Installed in `apps/api/.venv` | MIT | 1.2.20, 1.8.0, 1.5.0 (langchain-anthropic 1.7.10, langchain-openai 1.7.4) |

Links below point at the default branch. The content was read at the commits above.

## TL;DR

1. **Every strong harness has the same shape.** The loop itself is small and fixed and knows no features. Features plug into a few named seams:
   - building the context;
   - shaping what is sent to the model;
   - checking a tool call before it runs;
   - shaping a tool's answer;
   - lifecycle events and the end of a run.

   OpenCode registers even its built-in tools as plugins ([tool/plugin/read.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool/plugin/read.ts)). Goose has unrolled its loop into an ordered list of about 30 "operations", with the model call last ([state_machine_builder.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/state_machine_builder.rs)). Codex adds a tool by registering a handler, not by touching the turn loop ([spec_plan.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/spec_plan.rs)).
2. **Where several voices judge a tool call, the most restrictive one wins.**
   - Claude Code: `deny` beats `defer`, which beats `ask`, which beats `allow`, and a hook's `allow` can't bypass a deny or ask rule ([SDK hooks](https://code.claude.com/docs/en/agent-sdk/hooks), [permissions](https://code.claude.com/docs/en/permissions)).
   - Codex: "Hook denials always win" ([approvals.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/approvals.rs)).
   - Goose: Deny beats RequireApproval beats Allow ([tool_inspection.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/tool_inspection.rs)).
   - OpenHands: the worst case of all analyzers counts, and an analyzer that fails counts as HIGH risk ([ensemble.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/security/ensemble.py), [analyzer.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/security/analyzer.py)).
   - OpenCode is the counter-example. Each tool calls the permission check itself, the registry "performs no execution authorization", and a plugin hook can turn `ask` into `allow` ([tool/AGENTS.md](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool/AGENTS.md), [permission.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/permission.ts)).

   BotDesk already has the stronger core (one door, `prepare_call → approval_gate → execute_tool`). What it lacks is **a place where new checks plug in that can only tighten**.
3. **BotDesk's ripple is concrete, not a feeling.**
   - Adding one tool answered inside the graph touches five or six files: `build.py`, five `Literal` route types in `routing.py`, `FREE_TOOLS` in `model_step.py`, the tool list in `model_call._with_tools`, a handler in `core_tools.py`, and its spec module.
   - `call_model` does about 16 jobs, and `build_prompt` takes 15 arguments.
   - `RunState` is one flat dict of 37 keys.
   - The after-tool logic (loop guard notes) is written twice, in `finish_call` and `run_reads`.
4. **The fix is "run features" that run inside the nodes we already have, never as new nodes.** LangChain's middleware adds one graph node per middleware hook, named after the middleware (`f"{m.name}.before_model"` in the installed `langchain/agents/factory.py`). That would tie the graph's node names to the feature list. Our paused runs resume by node name (ADR 0004 §8), so that would break them. Instead:
   - each existing node calls a small dispatcher, and the dispatcher calls every feature's hook in a fixed order;
   - in-graph tools get one registry and one new node.

**Top 5 to do:**

1. **Harness contract tests first:** a step-scripted fake model, a snapshot of the graph's node names, and "a check can only tighten" tests. (S)
2. **A `check_call` seam** inside `prepare_call` and `run_reads`, sharing one prepare function. It can only turn a decision stricter, fails closed to *ask*, and its verdict goes into the decision trace. Per-tool limits, conditional asks and a classifier's second look all plug in here later. (S)
3. **One registry and one node (`core_tool`) for tools answered in the graph.** The three old nodes stay as thin wrappers for paused runs. (S–M)
4. **A `shape_answer` seam** for what the model reads of a tool result. The loop guard and `fit` move into it, then offloading and `read_result` come as its first new feature. (S)
5. **Retry once on context overflow**, using `ContextOverflowError`, which both installed providers already raise. It would sit in the model-call layer. (S)

The full ranked list is in [section 5](#5-ranked-harness-improvements).

---

## 0. BotDesk's harness today, and where changes ripple

The graph is in [build.py](../../apps/api/src/runtime/graph/build.py): `load_context → recall → call_model → prepare_call → (execute_tool | approval_gate → recheck_call | hand_off) → finish_call`, plus `find_tools`, `read_skill`, `update_plan`, `run_reads`, `save_progress`, `wait_for_tasks`, `save_reply`, `remember`. Nodes are never renamed or removed, because paused runs resume by node name (comment in `build_graph`).

What it takes today to add one kind of capability:

| To add… | Files touched today | Why |
|---|---|---|
| A tool answered in the graph (like `find_tools`, or a future `read_result`) | `build.py` (node + edges), `routing.py` (`_route_of` and five `Literal` return types), `model_step.py` (`FREE_TOOLS`), `model_call.py` (`_with_tools` spec list), `core_tools.py` (handler), the spec module | Routing is an `if` chain over names. The tool list and free-step list are separate constants |
| A new part of the system prompt (memories, teammates, task brief, skills, more tools, computer note, chat summary) | `prompt.py` (`build_prompt` gets a new argument; it has 15), `model_step.py` (computes and passes it), `state.py` (a key), often `context.py` | Every prompt part is an argument of one function, filled in by `call_model` |
| A check before a tool runs (for example a per-run limit) | `tool_pipeline.prepare` **and** `run_reads` (which calls `prepare` itself and has its own batching rules) | No seam; preparing a call is written in two places |
| Something done to every tool answer (a note, a cut, a redaction) | `finish_call` **and** `run_reads` | The loop guard note is already duplicated there |
| Anything about the model call (overflow retry, caching, a fallback) | `model_step.call_model` (about 16 jobs: step start, stop, limits, bot refresh, toolset, tool preselection, offer, prompt, model choice, price, budget, send-now messages, compaction, backup failover, free steps, answer reminder) and `model_call.py` | Step policy and one attempt are mixed in one function |
| Any per-run memory a feature needs | `state.py` (a new top-level key of 37), every reader uses `.get` with a default | One flat `RunState`, no per-feature space |
| A new kind of live event | `reporter.add(db, "kind", {...})` with a free-form dict wherever it happens | Event kinds and payloads aren't defined in one place |

The rules any redesign must keep:

- **One tool pipeline** that nothing bypasses ([tool_pipeline.py](../../apps/api/src/runtime/tool_pipeline.py)).
- **Node names never change.**
- **Risk classes, taint and security levels stay authoritative** ([policy.py](../../apps/api/src/runtime/policy.py)).
- **Every node is safe to run twice** (ADR 0004 §4.1).

---

## 1. What each harness does

### 1.1 OpenCode (v2, Effect-TS)

**Surprise:** the `dev` branch is OpenCode 2, rebuilt on Effect-TS. The v1 files most write-ups describe are gone: `session/prompt.ts` as the loop, `Tool.define`, `ProviderTransform` and `.opencode/tool/`. The runtime is in `packages/core/src`, with its own LLM library in `packages/ai` and the plugin API in `packages/plugin` ([v1→v2 plugin migration](https://opencode.ai/docs/build/plugins/migrate-v1)).

- **Loop shape.** There are three layers:
  - **A drain loop** ([runner/llm.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/llm.ts)). It pulls work from a durable inbox (prompts, steers, `/compact`) and runs steps until nothing is pending.
  - **A step policy** (`runStep`, same file). It compacts if due, checks the agent's step limit, builds the request, and matches the attempt's outcome: `Completed`, `Retry`, `OutputLimit`, `Compacted`, `RecoverFull`. At the step limit it adds a closing prompt and sets `toolChoice: "none"`. It keeps the tool definitions so the provider's cached prefix survives ([max-steps.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/max-steps.ts)).
  - **One attempt** ([runner/step.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/step.ts)). It streams the model, starts each tool call while the stream continues, truncates output, and publishes events.

  Whether to continue is worked out from the tool events ([publish-stream-event.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/publish-stream-event.ts)). Retries follow one policy module, and a plugin hook may change the decision ([model-retry.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/model-retry.ts)).
- **Tools.** A tool is one object: name, input schema, description, and `execute(input, context)` ([schema/src/tool.ts](https://github.com/anomalyco/opencode/blob/dev/packages/schema/src/tool.ts)).
  - Built-in, plugin and MCP tools all register the same way, through `ctx.tool.transform(editor => editor.add(...))`. "The latest valid active registration for the same effective name wins" ([tool/AGENTS.md](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool/AGENTS.md)).
  - Registries are rebuilt by replaying every registered transform in order ([state.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/state.ts)).
  - **Adding a tool never touches the loop.**
  - Big outputs are cut at 2,000 lines or 50 KB. The full output is kept in a file (7 days) whose path goes in the result's metadata ([tool-output.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool-output.ts)). That is the "offload and re-read" pattern.
- **Permissions** ([permission.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/permission.ts), [policy.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/permission/policy.ts), [docs](https://opencode.ai/docs/permissions)).
  - Rules are `{action, resource, effect}`, and the last match wins. No match means `ask`.
  - Several resources combine as deny > ask > allow. Where nobody can answer, `ask` becomes `deny`.
  - **Each tool asserts permission itself.** The tool guide says: "The registry has no `Permission.Service` dependency and performs no execution authorization". Hiding a denied tool is "catalog visibility, not execution authorization".
  - The `permission.evaluate` plugin hook may change the effect, so it can loosen `ask` to `allow`.
  - A user's "no" is raised as a defect so a tool can't catch it and turn it into ordinary output. That part is a good idea.
- **Hooks.** A plugin is `{ id, effect(ctx) }` ([plugin.ts](https://github.com/anomalyco/opencode/blob/dev/packages/plugin/src/effect/plugin.ts)). It gets two kinds of seam:
  - registry **transforms**;
  - runtime **hooks**, each receiving one mutable event. Examples:
    - `session.context`: edit `system`, `messages` and `tools` before the model call;
    - `session.compaction`: edit the request, or skip the model;
    - `session.retry`;
    - `tool.execute.before`: change the tool or input, or reject;
    - `tool.execute.after`;
    - `permission.evaluate`;
    - `shell.create.before`.

  One function, `trigger(domain, name, event)`, runs every callback in registration order ([plugin/hooks.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/plugin/hooks.ts)). Built-in plugins load first, then user plugins, then internal "post" plugins ([plugin/internal.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/plugin/internal.ts)).
- **Events.**
  - Event types are defined once as durable or ephemeral ([schema/src/event.ts](https://github.com/anomalyco/opencode/blob/dev/packages/schema/src/event.ts)): `session.step.started`, `session.tool.called`, `session.compaction.ended` and others ([session-event.ts](https://github.com/anomalyco/opencode/blob/dev/packages/schema/src/session-event.ts)).
  - The bus stores durable events with a sequence number per session and can replay them ([bus.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/bus.ts)).
  - Message rows are a **projection** of events ([projector.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/projector.ts)).
  - Clients read the events over SSE ([server event handler](https://github.com/anomalyco/opencode/blob/dev/packages/server/src/handlers/event.ts)). How the TUI consumes them: not verified.
- **Compaction** is its own module; the loop only calls `compact` and `precompute` ([compaction.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/compaction.ts)).
  - It triggers at the context window minus max(15 %, 16,000 tokens).
  - After a provider overflow it retries with a shrinking budget (0.85, 0.7, 0.5, 0.35).
  - It keeps about 15k recent tokens whole and writes the summary with a hidden `compaction` agent.
  - It starts the summary 60k tokens early, in the background, while the cache is warm.
- **Agents and subagents.**
  - Agents are config: model, prompt, mode `primary`/`subagent`, steps, permissions ([schema/src/agent.ts](https://github.com/anomalyco/opencode/blob/dev/packages/schema/src/agent.ts), [docs](https://opencode.ai/docs/agents)).
  - The `subagent` tool checks depth and permission, then creates a child session ([subagent.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool/plugin/subagent.ts)). It returns at once, and the child's final text comes back later as a `<background-result>` message ([subagent-completion.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/subagent-completion.ts)).
- **Testing.**
  - `TestLLM` is a scripted queue of answers (`TestLLM.text`, `toolCall`, `failAfter`, `hangAfter`) with a request log ([packages/ai/src/testing.ts](https://github.com/anomalyco/opencode/blob/dev/packages/ai/src/testing.ts)).
  - Loop tests cover the runner, step, retry, tool events and compaction ([session-runner.test.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/test/session-runner.test.ts)).
  - Recorded HTTP fixtures are replayed ([session-runner-recorded.test.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/test/session-runner-recorded.test.ts)).

### 1.2 OpenAI Codex CLI (Rust)

- **Loop shape.** `run_turn` lives in [session/turn.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/session/turn.rs).
  - Each pass takes input typed mid-turn, runs hooks, and fixes one "step context" so "context, advertised tools, and tool calls share one request view".
  - It then samples the model. Tool calls start as soon as their item finishes streaming ([stream_events_utils.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/stream_events_utils.rs)).
  - It loops while a follow-up is needed, then runs the Stop hooks.
  - Kinds of work are separate `SessionTask` implementations: regular, compact, review, user shell ([tasks/mod.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tasks/mod.rs)).
- **Tools.** Every tool implements one trait, `ToolExecutor` ([tool_executor.rs](https://github.com/openai/codex/blob/main/codex-rs/tools/src/tool_executor.rs)), with these methods:
  - `spec()`;
  - `exposure()`: `Direct`, `Deferred` (found through tool search), `Hidden`…;
  - `supports_parallel_tool_calls()`, which defaults to `false`;
  - `handle()`.

  Handlers are registered in one plan ([spec_plan.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/spec_plan.rs)) and dispatched by a router ([router.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/router.rs)). Parallel-safe tools take a read lock and all others a write lock, so tools run one at a time unless they opt in ([parallel.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/parallel.rs)).
- **One door for approval.** `ToolOrchestrator::run`: "Coordinates tool approval, sandbox selection, and retries after sandbox denial" ([orchestrator.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/orchestrator.rs)).
  - Each tool states its approval requirement: `Skip`, `NeedsApproval`, `NeedsHumanApproval` or `Forbidden` ([sandboxing.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/sandboxing.rs)).
  - Shell commands also meet prefix rules (`allow`/`prompt`/`forbidden`) ([execpolicy README](https://github.com/openai/codex/blob/main/codex-rs/execpolicy/README.md)).
  - Permission-request hooks run first, and "Hook denials always win" ([approvals.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/approvals.rs)).
  - A request then goes to the user or to an LLM reviewer ("Guardian", [core/src/guardian](https://github.com/openai/codex/tree/main/codex-rs/core/src/guardian)) that can approve.
- **Events.** Submissions go in and events come out ("SQ (Submission Queue) / EQ (Event Queue) pattern", [protocol.rs](https://github.com/openai/codex/blob/main/codex-rs/protocol/src/protocol.rs)). Front ends (TUI, `exec`, the JSON-RPC app server) all read the same event stream.
- **History and compaction.**
  - A `ContextManager` owns the transcript ([history.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/context_manager/history.rs)).
  - Auto-compaction triggers at a token limit that defaults to 90 % of the window ([context_window.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/session/context_window.rs), [openai_models.rs](https://github.com/openai/codex/blob/main/codex-rs/protocol/src/openai_models.rs)), including mid-turn.
  - Compaction keeps recent user messages up to 20k tokens, adds a summary and puts the initial context back ([compact.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/compact.rs)).
  - Sessions are recorded as JSONL "rollouts" that can be resumed or forked ([recorder.rs](https://github.com/openai/codex/blob/main/codex-rs/rollout/src/recorder.rs)).
- **Hooks** ([protocol/src/hooks.rs](https://github.com/openai/codex/blob/main/codex-rs/protocol/src/hooks.rs)).
  - Events: `pre_model_request`, `post_model_request`, `pre_tool_use`, `permission_request`, `post_tool_use`, `pre_compact`, `post_compact`, `session_start`, `session_end`, `user_prompt_submit`, `subagent_start`, `subagent_stop`, `stop`, `interrupt`.
  - Handlers are commands, MCP tools, prompts or agents, with a `Continue` or `Block` failure policy.
- **Subagents.** `spawn_agent`, `send_input`, `wait_agent` and `close_agent` tools start child threads that talk through a mailbox ([multi_agents_spec.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/handlers/multi_agents_spec.rs)).
- **Testing.** A mock Responses server (wiremock) streams scripted SSE events, for example `ev_function_call(call_id, name, args)` and `mount_sse_sequence` ([tests/common/responses.rs](https://github.com/openai/codex/blob/main/codex-rs/core/tests/common/responses.rs)). A builder starts a real session against it ([test_codex.rs](https://github.com/openai/codex/blob/main/codex-rs/core/tests/common/test_codex.rs)). An example is the approval tests that wait for an `ExecApprovalRequest` event ([approvals.rs suite](https://github.com/openai/codex/blob/main/codex-rs/core/tests/suite/approvals.rs)).

### 1.3 Goose

**Surprise:** Goose's loop is no longer `agent.rs`. It is "oi-kit's agent loop, unrolled into a state machine you assemble yourself", and the agent "is a function of the persisted conversation, not of in-memory loop state" ([oi-kit-agent README](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-agent/README.md)).

- **Loop shape.** A machine holds an ordered list of steps. Each pass runs the first `Operation` that applies, then applies its effects, and stops when nothing applies ([machine.rs](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-agent/src/machine.rs)).
  - Goose's list has about 30 operations ([state_machine_builder.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/state_machine_builder.rs)), among them: slash commands, `ContextRelevance`, `Compaction`, `FinalOutput`, `ToolApproval`, skills, recipes, the MCP `Extension` calls, `UnhandledToolCalls`, `Subagent`, `Steer`, `ToolPairCompaction`, `Retry`, `EmptyResponse`, `StopHook` and `MaxTurns`.
  - **The model call is the last step**, run only when the conversation ends on a user or tool message.
  - **Each feature is one operation, and adding a feature means adding one to the list.** This is the purest version of "one thing, one effect" found.
- **Tools.** All tools come from extensions: built-in MCP servers, in-process "platform" extensions, or external MCP servers ([extension_config.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/extension_config.rs), [platform_extensions/mod.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/platform_extensions/mod.rs)). Names are prefixed `extension__tool`. A turn's tool calls run at the same time ([mcp/batch.rs](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-agent/src/mcp/batch.rs)).
- **Permissions are a pipeline of inspectors** ([tool_inspection.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/tool_inspection.rs)).
  - The inspectors are Security, Egress, Adversary (an LLM review), Permission and Repetition.
  - Each returns `Allow`, `Deny` or `RequireApproval`. An inspector that fails is logged and skipped.
  - Results merge as Deny > RequireApproval > Allow. In the code's words: "This inspector allows it, but don't override other inspectors' decisions".
  - Modes are `Auto`, `Approve` and `SmartApprove`. The old `chat` mode now loads as `Approve` ([goose_mode.rs](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-provider-types/src/goose_mode.rs)).
  - In SmartApprove, an LLM can judge an unknown tool read-only and **allow** it ([permission_inspector.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/permission/permission_inspector.rs)).
  - An approval yields the turn. The answer is saved, and the next pass re-enters the pipeline ([tool_approval.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/state_machine/tool_approval.rs)).
- **Context.** Compaction runs either inside the normal model call or as a separate call that "recovers from context-length errors" ([compaction/mod.rs](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-agent/src/compaction/mod.rs)).
  - Old messages are hidden from the model but stay visible to the user, and the client gets a `HistoryReplaced` event ([events.rs](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-agent/src/events.rs)).
  - The default trigger is 80 % of the window ([smart context management](https://github.com/aaif-goose/goose/blob/main/documentation/docs/guides/sessions/smart-context-management.md)).
- **Extension seams.**
  - **Recipes** are YAML: instructions, extensions, parameters, sub-recipes, a response schema, and retry with shell success checks ([recipe/mod.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/recipe/mod.rs)).
  - **Subagents** come from `delegate`. They "know only instructions + source content" and return their final output; at most 5 run at once ([summon.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/platform_extensions/summon.rs)).
  - **Hooks** are read from a plugin's `hooks/hooks.json` and use the same event names as Claude Code (`PreToolUse`, `PostToolUse`, `SessionStart`, `Stop`…). Only command hooks are supported ([hooks/mod.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/hooks/mod.rs)).
- **Testing.**
  - A wiremock `DummyApi` drives state-machine lifecycle tests: tools, compaction, hooks, steering, cancellation ([dummy_api.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/state_machine/tests/dummy_api.rs)).
  - A recording provider replays real model answers keyed by a hash of the input ([testprovider.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/providers/testprovider.rs)).

### 1.4 Claude Code and the Claude Agent SDK (docs only)

- **Loop shape.** The loop is prompt → model → tools → repeat until an answer has no tool calls. It's capped by `max_turns` and `max_budget_usd`, and subagents' spend counts toward the budget ([agent loop](https://code.claude.com/docs/en/agent-sdk/agent-loop)).
  - Read-only tools run at the same time and state-changing tools one by one.
  - Compaction near the window emits a `compact_boundary` message.
- **Hooks** ([hooks reference](https://code.claude.com/docs/en/hooks)).
  - There are 33 events, including `PreToolUse`, `PermissionRequest`, `PostToolUse`, `PostToolBatch`, `Stop` (can make it continue), `SubagentStop`, `PreCompact`/`PostCompact` and `UserPromptSubmit`.
  - "All matching hooks for an event run in parallel".
  - A hook can add `additionalContext`, which is injected as a system reminder. Each string is capped at 10,000 characters.
  - A timed-out `PreToolUse` hook doesn't block, so "don't count on a stalled hook to act as a gate".
- **Precedence.**
  - Several `PreToolUse` hooks combine as "`deny` takes priority over `defer`, which takes priority over `ask`, which takes priority over `allow`"; "the most restrictive result applies" ([SDK hooks](https://code.claude.com/docs/en/agent-sdk/hooks)).
  - Rules are checked deny, then ask, then allow, and "An allow rule can't carve an exception out of a deny rule".
  - "PreToolUse hook decisions don't bypass permission rules … a matching ask rule still prompts even when the hook returned `allow`" ([permissions](https://code.claude.com/docs/en/permissions)).
  - The SDK's full order: hooks → deny rules → ask rules → permission mode → allow rules → `canUseTool` callback ([SDK permissions](https://code.claude.com/docs/en/agent-sdk/permissions)).
  - A hook's `updatedInput` "flows through the normal permission evaluation" ([SDK hooks](https://code.claude.com/docs/en/agent-sdk/hooks)).
- **Subagents** ([sub-agents](https://code.claude.com/docs/en/sub-agents)). Each has its own context, tools (`tools` / `disallowedTools`), model, `permissionMode`, hooks, `maxTurns` and `effort`, and "returns only the summary".
  - A parent in `bypassPermissions`, `acceptEdits` or auto mode overrides the subagent's own mode. A plan-mode parent keeps the subagent in plan mode.
- **Plugins** bundle skills, commands, agents, hooks, MCP and LSP servers, output styles and monitors under one namespace ([plugin manifest reference](https://code.claude.com/docs/en/plugins-reference)).

### 1.5 OpenHands Software Agent SDK

- **Design rules.** The docs' four principles ([design](https://docs.openhands.dev/sdk/arch/design)):
  - "Stateless by Default, One Source of Truth for State" ("Keep everything stateless, with exactly one mutable state");
  - "Strict separation of concerns";
  - "Composable Components";
  - optional sandboxing.

  The components are Agent, Conversation, Events, Tools, Condenser, Security, LLM and Workspace ([overview](https://docs.openhands.dev/sdk/arch/overview)).
- **State is an event log.** `ConversationState` keeps a persistent, append-only `EventLog` with branches, and an execution status: `idle`, `running`, `paused`, `waiting_for_confirmation`, `finished`, `error` or `stuck` ([state.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/conversation/state.py), [event_store.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/conversation/event_store.py)).
  - A step first runs any tool calls still waiting for results ("implicit confirmation"), then asks the model ([agent.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/agent/agent.py)). That is the same idea as our resume after approval.
- **Condensers** have one method, `condense(view) -> View | Condensation`, and chain through a `PipelineCondenser` ([base.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/context/condenser/base.py), [pipeline_condenser.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/context/condenser/pipeline_condenser.py)).
  - A condensation is itself an event, so nothing is deleted.
  - The `View` sent to the model enforces properties that providers require (tool-call matching, batch atomicity, observation uniqueness), so a condenser can't break a tool call/result pair ([view.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/context/view/view.py), [properties/](https://github.com/OpenHands/software-agent-sdk/tree/main/openhands-sdk/openhands/sdk/context/view/properties)).
  - When the provider says the context window is exceeded, the agent asks the condenser to condense and retries (`agent.py`).
- **Security has two separate parts.** A **SecurityAnalyzer** says how risky an action is ([analyzer.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/security/analyzer.py)). A **ConfirmationPolicy** decides whether that risk needs a person (`AlwaysConfirm`, `NeverConfirm`, `ConfirmRisky(threshold)`; [confirmation_policy.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/security/confirmation_policy.py)).
  - "An analyzer error defaults that action to HIGH risk".
  - `EnsembleSecurityAnalyzer` takes "the worst-case risk across all of them" ([ensemble.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/security/ensemble.py)).
  - Each verdict is saved as a `SecurityAnalysisEvent`.
  - This matches BotDesk's split between risk class and policy.
- **Hooks:** `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `SessionStart`, `SessionEnd` and `Stop`. Decisions are `allow` or `deny`, and `ask` is commented out as future work ([hooks/types.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/hooks/types.py)). A stuck detector is its own module ([stuck_detector.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/conversation/stuck_detector.py)).
- **Testing.** There are many narrow tests per behaviour, for example `test_security_policy_integration.py`, `test_agent_context_window_condensation.py` and `test_parallel_executor_locking.py` ([tests/sdk/agent](https://github.com/OpenHands/software-agent-sdk/tree/main/tests/sdk/agent)).

### 1.6 pi (earendil-works/pi, formerly pi-mono)

A deliberately small loop configured with a handful of callbacks ([agent/src/types.ts](https://github.com/earendil-works/pi/blob/main/packages/agent/src/types.ts)):

- **`transformContext(messages)`** works on app-level messages: pruning, injecting context.
- **`convertToLlm(messages)`** turns app messages into provider messages and filters out UI-only ones. Both callbacks carry the contract "must not throw or reject. Return a safe fallback value instead."
- **`beforeToolCall`** can only `block` (with a reason) or ask to `terminate`.
- **`afterToolCall`** can replace parts of the result: content, details, error flag. Omitted fields stay as they were.
- **`getSteeringMessages` / `getFollowUpMessages`** handle messages typed while the agent works.
- **`toolExecution`** is `"sequential"` or `"parallel"`.
- **`AgentEvent`** is a closed union: `agent_start`, `turn_start`, `message_update`, `tool_execution_start/update/end`, `turn_end` and `agent_end`.

The coding agent adds extensions on top. Extensions subscribe to events such as `context`, `tool_call`, `tool_result`, `session_compact` and `turn_end`, and can `registerTool`, `registerCommand` and `registerProvider` ([extensions/types.ts](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/src/core/extensions/types.ts)).

**The idea to copy:** keep the app's own record (our `turns` and `history`) separate from what is sent (the prompt we build each step). Then make every context feature a transform that can't throw.

### 1.7 LangChain middleware, as a pattern only

`AgentMiddleware` (installed `langchain/agents/middleware/types.py`, langchain 1.5.0) has:

- `before_agent`, `before_model`, `after_model`, `after_agent`;
- `wrap_model_call` and `wrap_tool_call`. These are composed so the "first in list becomes outermost layer" (`factory.py`, `_chain_model_call_handlers`);
- a per-middleware `state_schema`, so each middleware owns its own state keys;
- a `trace_policy`.

Two facts rule out using it directly in our graph:

- `create_agent` adds a graph node per middleware hook, named after the middleware (`graph.add_node(f"{m.name}.before_model", …)`, installed `factory.py`). Adding or removing a middleware therefore changes the node set, and our paused runs resume by node name.
- Its tool node runs tools itself, which opens a second path beside our pipeline. The [frameworks note](agent-frameworks-and-built-ins.md#2-langchain-1x-agents-and-middleware) covers this.

The interface shape (before/after/wrap, state per feature, a fixed order) is still the right one to copy.

---

## 2. What they share, and how BotDesk compares

| Pattern | OpenCode | Codex | Goose | Claude Code | OpenHands | pi | BotDesk today |
|---|---|---|---|---|---|---|---|
| **Small loop that knows no features** | Drain → step policy → attempt | `run_turn` + `SessionTask` kinds | Ordered operations, model call last | Fixed loop + hooks | `step()` + components | One loop + callbacks | Fixed graph, but `call_model` does ~16 jobs |
| **Tools added by registration** | `ctx.tool.transform` (built-ins too) | `ToolExecutor` + `spec_plan` | Extensions (MCP) | Built-ins, MCP, plugins | Tool classes + registry | `registerTool` | Plugins: yes (`ToolRegistry`). In-graph tools: no (if-chain, 5–6 files) |
| **One approval door** | **No**: each tool asserts | Yes: `ToolOrchestrator` | Yes: inspector pipeline | Yes: fixed 6-step order | Yes: analyzer + policy | `beforeToolCall` | **Yes**: `prepare_call → approval_gate → execute_tool` |
| **Many checks, most restrictive wins** | Deny > ask > allow across resources; hook can loosen | Hook deny always wins | Deny > Approval > Allow | Deny > defer > ask > allow; hooks can't bypass rules | Worst case; error = HIGH | Block only | Policy + approval rules; **no seam for more checks** |
| **Context assembly separate from loop** | `session.context` hook | Step context, AGENTS.md | `ContextRelevance`, skills ops | `additionalContext` | Prompt sections, condenser | `transformContext` / `convertToLlm` | `build_prompt(15 args)` inside `call_model` |
| **Compaction as its own module, with an event** | `compaction.ts`, `compaction.*` events | `compact.rs`, `ContextCompacted` | `CompactionOperation`, `HistoryReplaced` | `compact_boundary`, Pre/PostCompact | Condensation event, `View` invariants | Extension event | `compaction.py` (chars, no event) |
| **Overflow → compact and retry** | Yes (shrinking budget) | Yes (mid-turn) | Yes (standalone mode) | Compacts near the limit; retry on overflow not documented | Yes | Not verified | No (400/413 fails the run) |
| **Typed events as the one output** | `Event.durable`, projections | `EventMsg` | `AgentEvent` | SDK message types | Typed events | `AgentEvent` union | `run_events` rows, free-form `kind` + dict |
| **Feature state kept apart** | Per-service state | `TurnState`, extensions | Derived from conversation | Hooks hold none | One state, many event types | App messages | One flat `RunState` (37 keys) |
| **Harness tests with a scripted model** | `TestLLM`, recordings | Mock SSE server | `DummyApi`, recordings | (closed) | Narrow unit tests | Not verified | `StandInModel` (`/tool` text command), `ScriptedModel` (text only) |

**Reading the table:** BotDesk's safety core already matches the best of them. The gaps are all about **where a new feature goes**. That means seams for checks, context and answers; a registry for in-graph tools; per-feature state; and typed events.

---

## 3. A seam design for BotDesk: "run features"

*"Run feature" is a working name for code, not UI. If adopted, settle it in GLOSSARY.md with the domain-modeling skill ("Plugin" is taken: a plugin is a source of tools).*

### 3.1 Rules the seams keep

1. **No feature adds a graph node.** Seams run **inside** the existing nodes. This is the lesson of LangChain's per-middleware nodes (§1.7). Tools answered in the graph share **one** new node, added once (§3.4).
2. **One door stays one door.** No seam runs a tool, and no seam makes up a tool result. Only `tool_pipeline.execute` (from `execute_tool` and `run_reads`) runs tools, and `hand_off` hands off. This is Codex's orchestrator rule and the opposite of OpenCode's per-tool asserts.
3. **Stricter only.** A check answers *no opinion*, *ask* or *deny*, merged as deny > ask > auto (Claude Code, Goose, OpenHands). Only the approval rules (ADR 0026), already inside `tool_pipeline.prepare` and bounded by fixed limits, may turn *ask* into *auto*. They stay outside the seam.
   - Checks run **after** the rules, so *Always allow* never silences a check. Claude Code works the same way: a hook `allow` doesn't skip ask rules.
4. **Fail closed for safety, fail open for context.**
   - A check that raises means *ask*, with "A safety check couldn't run" on the card. OpenHands does the same: an analyzer error counts as HIGH.
   - A context or answer shaper that raises returns its input unchanged and is logged. This is pi's "must not throw … return a safe fallback".
5. **Safe to run twice.** Hooks are functions of the run's state and fresh reads. Writes happen only through the node's own transaction or a typed event the node saves. A hook never calls a model, except features whose model calls are recorded as usage (a summarizer).
6. **Taint only rises.** A feature may set `tainted`, never clear it. A context part from outside is marked untrusted, and the assembler wraps it in `<untrusted-content>`; the feature doesn't.
7. **Each feature owns its state.** It gets a namespaced slot, not a new top-level key (§3.5), the way LangChain gives each middleware its own `state_schema`.

### 3.2 The seams

Six seams plus a registry. Each runs inside a node that already exists.

| Seam | Runs in | Input → output | Failure | Today's code that moves in | Next features that plug in |
|---|---|---|---|---|---|
| **`prompt_parts`** (context) | `call_model` | Step view → `PromptPart`s (text, `prefix` or `tail`, trusted or not) | Part skipped, logged | Roster, task brief, skills list, more-tools list, computer note, memories, chat summary (`build_prompt`'s 15 arguments) | Work notes, recalled results, plan reminder |
| **`shape_messages`** (what is sent) | `call_model`, after the prompt is assembled | Messages + budget → messages, as a chain like OpenHands' `PipelineCondenser` | Input unchanged | `compaction.compact`; send-now messages joining | Token budgets, offload notes, summarization inside a run (frameworks note items 2, 4, 5) |
| **`after_model`** | End of `call_model` | Answer + step view → feature update | No update | Empty-answer reminder, free steps | Refusal handling, "check before done" (Claude Code's `Stop` can continue; Goose's `RetryOperation` checks) |
| **`check_call`** (before a tool) | `prepare_call` and `run_reads`, right after `tool_pipeline.prepare` | Prepared call + step view → nothing, `ask(reason)` or `deny(reason)` | **Ask** | — | Per-run and per-tool limits, `needs_approval_when(args)`, a classifier's second look, argument guardrails (frameworks note items 7, 9) |
| **`shape_answer`** (after a tool) | `finish_call` and `run_reads` | What the model reads of a result → new text | Text unchanged | Loop-guard notes, `fit` | Offload with a "read more with `read_result`" note, secret redaction |
| **`on_finish`** | `save_reply` / `remember` | Final state → work done in the node's transaction or the background | Logged | Memories (`remember`) | Saving work notes, eval logging |
| **Core-tool registry** | One `core_tool` node, plus the three old nodes as wrappers | Tool name → handler | The model is told the tool failed | `find_tools`, `read_skill`, `update_plan` | `read_result`, `search_result` |

The model call itself (budget check, output cap, backup model, overflow retry, caching) is **not** a seam. It stays one module with a clear outcome type (§5 item 9), as OpenCode separates `runStep` from `attempt` and Codex `run_turn` from `run_sampling_request`.

### 3.3 Sketch

```python
# runtime/features/base.py
@dataclass(frozen=True)
class PromptPart:
    text: str
    position: Literal["prefix", "tail"]  # prefix: identical every step (cached); tail: may change per run
    trusted: bool = True                 # False: the assembler wraps it in <untrusted-content>

@dataclass(frozen=True)
class Tighten:
    decision: Literal["ask", "deny"]
    reason: str  # for the approval card, or told to the model on deny
    trace: str   # appended to decision_trace, e.g. "check=tool_limits → ask"

class RunFeature:
    """One capability of the harness. Every hook is optional and defaults to doing nothing."""
    name: ClassVar[str]
    core_tools: ClassVar[tuple[CoreTool, ...]] = ()

    def prompt_parts(self, run: StepView) -> list[PromptPart]: return []
    def shape_messages(self, messages: list[BaseMessage], run: StepView) -> list[BaseMessage]: return messages
    def after_model(self, answer: AIMessage, run: StepView) -> FeatureUpdate | None: return None
    async def check_call(self, call: PreparedCall, run: StepView) -> Tighten | None: return None
    def shape_answer(self, text: str, call: CallView, run: StepView) -> str: return text
    async def on_finish(self, run: StepView) -> None: return None

# runtime/features/__init__.py — the order is part of the contract (cache stability, which note comes first)
FEATURES: tuple[RunFeature, ...] = (Plans(), Skills(), OnDemandTools(), Teammates(), Memory(), LoopGuard(), ResultFit(), Compaction())
```

- **Nodes call a small dispatcher, never a feature directly.** `prepare_call` would become:

  ```python
  prepared = tool_pipeline.prepare(...)                # policy + approval rules, as now
  prepared = await features.tighten(prepared, view)    # stricter only, merged, fails closed
  recorded = await tool_pipeline.record(...)           # the card shows the reason; trace shows which check
  ```

- **`StepView`** is a read-only view of `RunState`, `RunDeps` and the bot as it is now. Features then stop importing the graph's private helpers. Today `model_step.py` imports `_history_lines`, `_toolset`, `_teammates` and others from `context.py`.
- **After an approval**, `recheck_call` re-applies only `deny` verdicts, as it does for the lowered ceiling today. An `ask` was answered by the person.
- **`run_reads`** runs the same checks before batching. A call that a check turns into *ask* stops the batch and goes one at a time. One shared `prepare_one(...)` removes today's duplication between `prepare_call` and `run_reads`.

### 3.4 Tools answered in the graph: one registry, one node

- **What a core tool is.** A `CoreTool` has a spec for the model, a handler, `free_step: bool` and an `offered(view)` predicate, for example "only for a bot with skills".
  - The rule stays the one in `core_tools.py`: no side effect outside BotDesk, reads only the bot's own data, no approval, no `tool_executions` row.
  - Anything else is a plugin tool and goes through the pipeline, as `team.handoff` does.
- **What changes in the graph.** Routing looks names up in the registry instead of an `if` chain, and new names go to a new `core_tool` node.
  - `find_tools`, `read_skill` and `update_plan` stay registered, because a checkpoint saved just before them may name them, and they delegate to the same handlers.
  - `FREE_TOOLS`, `_with_tools`'s fixed list and the routing `Literal`s are all derived from the registry.
- **Result:** adding `read_result` becomes one feature file plus tests.

### 3.5 Feature state

- **The key.** Add one key, `features: Annotated[dict[str, dict], merge_by_feature]`. It is missing in old checkpoints, where it reads as `{}`. Each feature reads and writes only `features[self.name]`.
  - This is a **new** key with a reducer, so values already saved don't change meaning.
  - Existing keys keep their current semantics. Moving `turns` to an append reducer would change how pending writes in saved checkpoints apply, so don't.
- **Narrower reads.** LangGraph lets a node declare a narrower `input_schema` (installed `langgraph/graph/state.py`, `add_node(..., input_schema=...)`). Use it for new nodes such as `core_tool`, so they read only what they need.

### 3.6 Events and order

- **Typed events.** Event kinds and payloads go in one module, as pydantic models, the way OpenCode defines `Event.durable` and Codex `EventMsg`. `reporter.add` then takes a model instead of a string and a dict.
  - Each feature lists the kinds it emits, for example `run_compacted` or `call_tightened`.
  - The web's types can be checked against the same list.
- **Order and caching.**
  - `prefix` parts are joined in `FEATURES` order, then `tail` parts. Memories and the chat summary stay at the end, as `prompt.py` does now.
  - A test asserts that the system prompt and tool list are byte-identical between two steps of one run. This is the cache-stability rule OpenCode follows when it keeps tool definitions at the step limit.

### 3.7 Testing the harness

1. **Feature unit tests.** Hooks are plain functions of a `StepView`, tested without the graph.
2. **Contract tests over every feature in `FEATURES`:**
   - no `check_call` result is looser than the decision it got, for every level × risk class × taint;
   - a check that raises gives *ask*;
   - a shaper that raises returns its input;
   - core-tool names are unique and never match a plugin tool's name;
   - the node names of `build_graph()` are a superset of a saved list, so adding passes and renaming or removing fails.
3. **A step-scripted model.** The existing `ScriptedModel` streams text only, and `StandInModel` calls tools only through a `/tool` command in the message. Add a model that takes a list of answers per step, each with text and tool calls, as OpenCode's `TestLLM.toolCall`, Codex's `mount_sse_sequence` and Goose's `DummyApi` do.
   - langchain-core's `GenericFakeChatModel` takes an iterator of `AIMessage`s, which can carry tool calls (installed `fake_chat_models.py`). Whether it streams tool calls through our `_stream_reply`: not verified.
4. **Evals** stay the behaviour check (16 cases in `apps/api/evals`).

### 3.8 Getting there, one slice at a time

Each slice is a pure refactor first, with the current tests green, then one new feature on top:

1. **Contract tests and the scripted model** (§3.7). They protect everything after.
2. **`check_call` + `prepare_one`**, then per-run tool limits (frameworks note item 7) as its first feature.
3. **The core-tool registry and `core_tool` node**, then `read_result` (frameworks note item 4).
4. **`shape_answer`**: move the loop guard and `fit` in, then add offloading.
5. **`prompt_parts`**: move one `build_prompt` argument per commit.
6. **`shape_messages`**: move `compact`, then token budgets and summarization inside a run.
7. **`after_model` and `on_finish`**: the reminder, free steps and memories.

An ADR records the seams and the stricter-only rule. It adds to ADR 0004 and changes none of it.

---

## 4. LangGraph and langchain-core built-ins to use instead of custom code

All checked in the installed source (`apps/api/.venv`). Items marked *(frameworks note)* are covered in more depth in [agent-frameworks-and-built-ins.md](agent-frameworks-and-built-ins.md#3-langgraph-features-we-dont-use-yet).

| Built-in | Where (installed) | Use it for | Don't |
|---|---|---|---|
| `langchain_core.exceptions.ContextOverflowError` | `langchain_core/exceptions.py`. Raised as `AnthropicContextOverflowError` when Anthropic says "prompt is too long" (`langchain_anthropic/chat_models.py`) and `OpenAIContextOverflowError` on `context_length_exceeded` (`langchain_openai/chat_models/base.py`) | Overflow recovery: compact harder and retry **once**, instead of failing on a 400/413. OpenAI-compatible providers (Groq, OpenRouter, Gemini) go through `ChatOpenAI`; whether their overflow errors carry `context_length_exceeded` is not verified | Retry after text streamed: the backup-model rule (nothing reached the chat yet) still applies |
| `add_node(..., timeout=TimeoutPolicy(run_timeout, idle_timeout))`, `runtime.heartbeat()` | `langgraph/types.py`, `langgraph/runtime.py` | Idle timeout on `call_model`. A tool call in `execute_tool` can call `heartbeat()` while it waits *(frameworks note)* | — |
| `retry_policy`, `error_handler`, `graph.set_node_defaults(...)` | `langgraph/graph/state.py` | Retries on pure nodes (`load_context`, `recall`, `find_tools`, `read_skill`, `core_tool`); one error handler that ends a run with a clear message *(frameworks note)* | Never on `execute_tool`, `hand_off` or `call_model`. `set_node_defaults` applies retries to **all** nodes, so don't put a retry policy there |
| `Runtime.control` (`RunControl.request_drain()` → `GraphDrained`) | `langgraph/runtime.py`, `langgraph/errors.py` | Clean worker shutdown *(frameworks note)* | — |
| `Runtime.execution_info.node_attempt` | `langgraph/runtime.py` (`ExecutionInfo`) | Lets a node know it is running again: log it, and test the safe-to-run-twice rule | Don't branch on it for safety: the `tool_executions` row stays the source of truth |
| `add_node(..., trace_policy=TracePolicy(process_inputs=..., process_outputs=...))` | `langgraph/types.py`. LangChain's middleware also has a `trace_policy` | Per-node redaction of what LangSmith records (ADR 0023): drop email bodies or tool results from traces while keeping timings | — |
| `add_node(..., input_schema=...)` | `langgraph/graph/state.py` | New nodes (`core_tool`) declare the slice of state they read | Don't retrofit old nodes for its own sake |
| Reducers (`Annotated[T, reducer]`) | LangGraph state | The new `features` key (§3.5) | Changing the reducer of an existing key |
| `count_tokens_approximately`, model profile `max_input_tokens` | `langchain_core/messages/utils.py`, `ModelProfile` | Token budgets in `shape_messages` *(frameworks note)* | — |
| `GenericFakeChatModel` | `langchain_core/language_models/fake_chat_models.py` | A starting point for the step-scripted test model (§3.7) | Not verified with our streaming path |
| `AgentMiddleware` / `create_agent` | `langchain/agents/` | Copy the interface shape only | Not as runtime: node per middleware, its own tool executor (§1.7) |
| `get_stream_writer()` / `stream_mode="custom"` | `langgraph/config.py` | — | Our reporter saves events that survive restarts; keep it |

---

## 5. Ranked harness improvements

Effort: **S** = one slice (a day or two), **M** = a few slices, **L** = a project. "Pattern" names who does it. Capability items from the earlier notes (caching, helpers, summarization…) are not repeated here: this list is about the **harness** they plug into.

| # | What | What it gives | Effort | Pattern from | Depends on |
|---|---|---|---|---|---|
| 1 | **Harness contract tests**: step-scripted model, node-name snapshot, stricter-only and fail-closed tests, cache-stability test | Every later refactor is safe; a renamed node fails CI, not a paused run | S | OpenCode `TestLLM`, Codex `core_test_support`, Goose `DummyApi` | — |
| 2 | **`check_call` seam** + one shared `prepare_one` for `prepare_call` and `run_reads`; verdicts in `decision_trace` | One place for limits, conditional asks, a classifier, argument guardrails; removes duplicated preparing | S | Codex orchestrator, Goose inspectors, Claude Code precedence, OpenHands ensemble | 1 |
| 3 | **Core-tool registry + `core_tool` node** (old nodes delegate) | A new in-graph tool is one file, not six | S–M | OpenCode tools as plugins, Codex `spec_plan` | 1 |
| 4 | **`shape_answer` seam** (loop guard and `fit` move in; offload + `read_result` first) | One place for what the model reads of a result; nothing lost to cuts | S | pi `afterToolCall`, OpenCode `tool-output.ts` | 3 for `read_result` |
| 5 | **Overflow retry** on `ContextOverflowError`: compact harder, retry once, record a `run_compacted` event | Long runs and small models stop failing on "too long" | S | OpenCode `recoverOverflow`, OpenHands condensation retry, Codex mid-turn compaction | — |
| 6 | **`StepView` + `features` state slot** | Features stop importing graph internals and stop adding top-level keys | S–M | LangChain `state_schema`, OpenHands one state | 2–4 |
| 7 | **`prompt_parts` seam** (`build_prompt`'s arguments become parts, with prefix/tail) | A new piece of context is one feature; prompt cache stays stable by test | M | OpenCode `session.context`, Claude Code `additionalContext`, pi `transformContext` | 6 |
| 8 | **`shape_messages` chain** that keeps tool call/result pairs intact by construction | Compaction, token budgets and summarization compose instead of colliding | M | OpenHands `PipelineCondenser` + `View` properties, OpenCode `compaction.ts` | 6, 5 |
| 9 | **Split `call_model` into step policy and one attempt**, with an outcome type (done, retry, overflow, backup, output limit) | The model call can grow (caching, effort, routing) without touching limits or prompts | M | OpenCode `runStep`/`attempt`, Codex `run_turn`/`run_sampling_request` | 5 |
| 10 | **Typed run events** in one module | Features declare what they emit; the web and tests read one schema | M | OpenCode `Event.durable`, Codex `EventMsg`, pi `AgentEvent` | — |
| 11 | **LangGraph node policies** (idle timeout + heartbeat, retries on pure nodes, error handler, drain) and **`TracePolicy` redaction** | Fewer stuck runs; traces without email bodies | S–M | Installed LangGraph 1.2 | — |
| 12 | **`after_model` "check before done"** as a feature | Fewer half-done answers (plan item 3) | S | Claude Code `Stop` hook, Goose `RetryOperation`, OpenHands critic | 7 |

**Build order:** 1 → 2 → 3 → 4 → 5, then 6 → 7 → 8, then 9, 10, 11 as they're needed; 12 last. Items 2–4 are where the owner will feel "one thing, one effect" first: the next three capabilities on the plan (tool limits, `read_result`, offloading) each become a single feature file.

---

## 6. Not adopting

- **LangChain middleware or `create_agent` as the runtime.** It adds a node per middleware hook, named after it, and runs tools in its own executor (§1.7).
- **Permission checked inside each tool, or hooks that loosen.** OpenCode's tools assert permission themselves, and its `permission.evaluate` hook can turn *ask* into *allow* (§1.1). We keep one door, and approval rules (ADR 0026) are the only thing that loosens, inside fixed limits.
- **Model judges that can approve.** Goose's SmartApprove lets an LLM allow an unknown tool, and Codex's Guardian reviews approvals on the user's behalf (§1.2, §1.3). A classifier at BotDesk may only escalate (frameworks note item 9).
- **User-written shell or HTTP hooks** (Claude Code, Codex, Goose). BotDesk is a shared web server: running an organization's commands on the API host would be a security hole. If ever needed, they run on a bot's Computer, through the pipeline.
- **Third-party code loaded as features.** OpenCode loads plugins from npm and folders into its process. Our plugin SDK stays tools-only. A plugin may at most declare a stricter-only `needs_approval_when(args)` that the `check_call` seam reads.
- **Rewriting the run as a pure event log** (OpenHands, OpenCode v2) or as a first-applicable operation machine (Goose). Both are clean, but replacing LangGraph's checkpoints would break resuming paused runs. Fixed nodes with seams inside get most of the isolation for a fraction of the risk.

## Open questions to settle before building

- **Name and glossary:** "run feature", or another word? Settle it with the domain-modeling skill (GLOSSARY.md has "Plugin" and "Skill"; nothing for this yet).
- **Re-checking after approval:** after a person approves, should only `deny` verdicts re-apply (proposed), or every check?
- **Rules versus checks:** may an *Always allow* rule ever silence a check? Proposed: no, as in Claude Code.
- **The `features` reducer:** confirm with a test that adding a new reducer key resumes old checkpoints, including ones with pending writes.
- **The scripted model:** does `GenericFakeChatModel` stream tool calls through `_stream_reply`, or do we extend `StandInModel`?
- **Per-bot switches:** should features have per-bot or per-org switches later (Goose's `default_enabled` on platform extensions, OpenCode's plugin config), or stay always on?

## Sources

**OpenCode** (`anomalyco/opencode`, branch `dev`, read at `f1b673ca8211`):

- Package and contributor guides:
  - [AGENTS.md](https://github.com/anomalyco/opencode/blob/dev/AGENTS.md)
  - [packages/core/AGENTS.md](https://github.com/anomalyco/opencode/blob/dev/packages/core/AGENTS.md)
  - [packages/core/src/tool/AGENTS.md](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool/AGENTS.md)
  - [packages/ai/AGENTS.md](https://github.com/anomalyco/opencode/blob/dev/packages/ai/AGENTS.md)
- The runner:
  - [runner/llm.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/llm.ts)
  - [runner/step.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/step.ts)
  - [runner/max-steps.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/max-steps.ts)
  - [runner/retry.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/retry.ts)
  - [runner/publish-stream-event.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/publish-stream-event.ts)
  - [model-retry.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/model-retry.ts)
- Tools:
  - [schema/src/tool.ts](https://github.com/anomalyco/opencode/blob/dev/packages/schema/src/tool.ts)
  - [core/src/tool.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool.ts)
  - [tool/runtime.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool/runtime.ts)
  - [tool/plugin/read.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool/plugin/read.ts)
  - [tool/plugin/subagent.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool/plugin/subagent.ts)
  - [tool-output.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool-output.ts)
- Permissions:
  - [permission.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/permission.ts)
  - [permission/policy.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/permission/policy.ts)
- Plugins:
  - [plugin/hooks.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/plugin/hooks.ts)
  - [plugin/internal.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/plugin/internal.ts)
  - [plugin/agent.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/plugin/agent.ts)
  - [plugin/src/effect/plugin.ts](https://github.com/anomalyco/opencode/blob/dev/packages/plugin/src/effect/plugin.ts)
- Events and state:
  - [bus.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/bus.ts)
  - [schema/src/event.ts](https://github.com/anomalyco/opencode/blob/dev/packages/schema/src/event.ts)
  - [schema/src/session-event.ts](https://github.com/anomalyco/opencode/blob/dev/packages/schema/src/session-event.ts)
  - [session/projector.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/projector.ts)
  - [server event handler](https://github.com/anomalyco/opencode/blob/dev/packages/server/src/handlers/event.ts)
  - [state.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/state.ts)
  - [util/src/effect/app-node.ts](https://github.com/anomalyco/opencode/blob/dev/packages/util/src/effect/app-node.ts)
- Sessions:
  - [session/compaction.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/compaction.ts)
  - [session/subagent-completion.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/subagent-completion.ts)
  - [schema/src/agent.ts](https://github.com/anomalyco/opencode/blob/dev/packages/schema/src/agent.ts)
- Models and providers:
  - [model-resolver.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/model-resolver.ts)
  - [models-dev.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/models-dev.ts)
  - [ai/src/cache-policy.ts](https://github.com/anomalyco/opencode/blob/dev/packages/ai/src/cache-policy.ts)
  - [ai/src/route/protocol.ts](https://github.com/anomalyco/opencode/blob/dev/packages/ai/src/route/protocol.ts)
- Tests:
  - [ai/src/testing.ts](https://github.com/anomalyco/opencode/blob/dev/packages/ai/src/testing.ts)
  - [session-runner.test.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/test/session-runner.test.ts)
  - [session-runner-recorded.test.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/test/session-runner-recorded.test.ts)
- Docs:
  - [plugins](https://opencode.ai/docs/plugins)
  - [migrate v1 plugins](https://opencode.ai/docs/build/plugins/migrate-v1)
  - [custom tools](https://opencode.ai/docs/custom-tools)
  - [permissions](https://opencode.ai/docs/permissions)
  - [agents](https://opencode.ai/docs/agents)
  - [server](https://opencode.ai/docs/server)

**Codex CLI** (`openai/codex`, branch `main`, read at `ec746e0366ab`):

- Session and loop:
  - [session/turn.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/session/turn.rs)
  - [session/handlers.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/session/handlers.rs)
  - [session/context_window.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/session/context_window.rs)
  - [stream_events_utils.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/stream_events_utils.rs)
  - [tasks/mod.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tasks/mod.rs)
  - [tasks/regular.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tasks/regular.rs)
- Tools:
  - [tools/parallel.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/parallel.rs)
  - [tools/registry.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/registry.rs)
  - [tools/router.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/router.rs)
  - [tools/spec_plan.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/spec_plan.rs)
  - [tool_executor.rs](https://github.com/openai/codex/blob/main/codex-rs/tools/src/tool_executor.rs)
  - [tool_spec.rs](https://github.com/openai/codex/blob/main/codex-rs/tools/src/tool_spec.rs)
  - [handlers/multi_agents_spec.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/handlers/multi_agents_spec.rs)
- Approvals and sandbox:
  - [tools/orchestrator.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/orchestrator.rs)
  - [tools/sandboxing.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/sandboxing.rs)
  - [tools/approvals.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/approvals.rs)
  - [exec_policy.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/exec_policy.rs)
  - [safety.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/safety.rs)
  - [execpolicy README](https://github.com/openai/codex/blob/main/codex-rs/execpolicy/README.md)
  - [core/src/guardian](https://github.com/openai/codex/tree/main/codex-rs/core/src/guardian)
- History and compaction:
  - [compact.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/compact.rs)
  - [context_manager/history.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/context_manager/history.rs)
  - [rollout/src/recorder.rs](https://github.com/openai/codex/blob/main/codex-rs/rollout/src/recorder.rs)
- Protocol and hooks:
  - [protocol/src/protocol.rs](https://github.com/openai/codex/blob/main/codex-rs/protocol/src/protocol.rs)
  - [protocol/src/hooks.rs](https://github.com/openai/codex/blob/main/codex-rs/protocol/src/hooks.rs)
  - [protocol/src/openai_models.rs](https://github.com/openai/codex/blob/main/codex-rs/protocol/src/openai_models.rs)
- Tests:
  - [tests/common/responses.rs](https://github.com/openai/codex/blob/main/codex-rs/core/tests/common/responses.rs)
  - [tests/common/test_codex.rs](https://github.com/openai/codex/blob/main/codex-rs/core/tests/common/test_codex.rs)
  - [tests/suite/approvals.rs](https://github.com/openai/codex/blob/main/codex-rs/core/tests/suite/approvals.rs)

**Goose** (`aaif-goose/goose`, branch `main`, read at `52b3d71647a1`):

- oi-kit agent:
  - [oi-kit-agent README](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-agent/README.md)
  - [machine.rs](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-agent/src/machine.rs)
  - [events.rs](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-agent/src/events.rs)
  - [mcp/batch.rs](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-agent/src/mcp/batch.rs)
  - [compaction/mod.rs](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-agent/src/compaction/mod.rs)
- Goose agents:
  - [state_machine_builder.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/state_machine_builder.rs)
  - [state_machine/tool_approval.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/state_machine/tool_approval.rs)
  - [extension_config.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/extension_config.rs)
  - [platform_extensions/mod.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/platform_extensions/mod.rs)
  - [platform_extensions/summon.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/platform_extensions/summon.rs)
- Permissions and inspectors:
  - [tool_inspection.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/tool_inspection.rs)
  - [permission_inspector.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/permission/permission_inspector.rs)
  - [goose_mode.rs](https://github.com/aaif-goose/goose/blob/main/crates/oi-kit-provider-types/src/goose_mode.rs)
- Recipes and hooks:
  - [recipe/mod.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/recipe/mod.rs)
  - [hooks/mod.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/hooks/mod.rs)
- Tests:
  - [tests/dummy_api.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/agents/state_machine/tests/dummy_api.rs)
  - [testprovider.rs](https://github.com/aaif-goose/goose/blob/main/crates/goose/src/providers/testprovider.rs)
- Docs:
  - [smart context management](https://github.com/aaif-goose/goose/blob/main/documentation/docs/guides/sessions/smart-context-management.md)

**Claude Code and the Claude Agent SDK** (docs, 2026-12-03):

- Claude Code:
  - [hooks reference](https://code.claude.com/docs/en/hooks)
  - [permissions](https://code.claude.com/docs/en/permissions)
  - [sub-agents](https://code.claude.com/docs/en/sub-agents)
  - [plugin manifest reference](https://code.claude.com/docs/en/plugins-reference)
- Agent SDK:
  - [agent loop](https://code.claude.com/docs/en/agent-sdk/agent-loop)
  - [permissions](https://code.claude.com/docs/en/agent-sdk/permissions)
  - [hooks](https://code.claude.com/docs/en/agent-sdk/hooks)

**OpenHands Software Agent SDK** (`OpenHands/software-agent-sdk`, branch `main`, read at `b9b1aa1edded`):

- Agent and conversation:
  - [agent/agent.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/agent/agent.py)
  - [conversation/state.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/conversation/state.py)
  - [conversation/event_store.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/conversation/event_store.py)
  - [conversation/stuck_detector.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/conversation/stuck_detector.py)
- Context:
  - [condenser/base.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/context/condenser/base.py)
  - [condenser/pipeline_condenser.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/context/condenser/pipeline_condenser.py)
  - [context/view/view.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/context/view/view.py)
  - [view/properties](https://github.com/OpenHands/software-agent-sdk/tree/main/openhands-sdk/openhands/sdk/context/view/properties)
- Security:
  - [security/analyzer.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/security/analyzer.py)
  - [security/confirmation_policy.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/security/confirmation_policy.py)
  - [security/ensemble.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/security/ensemble.py)
- Hooks:
  - [hooks/types.py](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/openhands/sdk/hooks/types.py)
- Tests:
  - [tests/sdk/agent](https://github.com/OpenHands/software-agent-sdk/tree/main/tests/sdk/agent)
- Docs:
  - [architecture overview](https://docs.openhands.dev/sdk/arch/overview)
  - [design principles](https://docs.openhands.dev/sdk/arch/design)

**pi** (`earendil-works/pi`, branch `main`, read at `76b7abc24bce`):

- [packages/agent/src/types.ts](https://github.com/earendil-works/pi/blob/main/packages/agent/src/types.ts)
- [packages/agent/src/agent-loop.ts](https://github.com/earendil-works/pi/blob/main/packages/agent/src/agent-loop.ts)
- [coding-agent extensions/types.ts](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/src/core/extensions/types.ts)

**Installed packages checked** (`apps/api/.venv`):

- `langgraph` 1.2.20:
  - `graph/state.py`: `add_node` parameters, `set_node_defaults`
  - `types.py`: `TimeoutPolicy`, `TracePolicy`, `CachePolicy`
  - `runtime.py`: `Runtime`, `ExecutionInfo`, `RunControl`
  - `errors.py`: `GraphDrained`
  - `config.py`: `get_stream_writer`
- `langchain` 1.5.0:
  - `agents/factory.py`: per-middleware node names, `_chain_model_call_handlers`
  - `agents/middleware/types.py`: `AgentMiddleware`, `ModelRequest`
- `langchain-core` 1.8.0:
  - `exceptions.py`: `ContextOverflowError`
  - `messages/utils.py`
  - `language_models/fake_chat_models.py`
- Providers:
  - `langchain-anthropic` 1.7.10 (`chat_models.py`: `AnthropicContextOverflowError`)
  - `langchain-openai` 1.7.4 (`chat_models/base.py`: `OpenAIContextOverflowError`)

**BotDesk code checked:**

- Graph:
  - `apps/api/src/runtime/graph/` (`build.py`, `state.py`, `deps.py`, `routing.py`, `model_step.py`, `model_call.py`, `tool_calls.py`, `core_tools.py`, `tool_offer.py`, `handoffs.py`, `reply.py`, `errors.py`)
- Runtime modules:
  - `runtime/tool_pipeline.py`
  - `runtime/compaction.py`
  - `runtime/loop_guard.py`
  - `runtime/event_bus.py`
  - `runtime/reporter.py`
  - `runtime/chat_model.py` (`StandInModel`)
- Tests and docs:
  - `tests/runs/test_runs_postgres.py` (`ScriptedModel`)
  - [backend guide](../backend/README.md)
  - [GLOSSARY.md](../../GLOSSARY.md)
