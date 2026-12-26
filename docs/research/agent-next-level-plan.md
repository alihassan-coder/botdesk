# Making BotDesk's agent next-level: the combined plan

Written 2026-12-03 from four research notes, each with its own sources:

- [coding-agents-on-bot-computers.md](coding-agents-on-bot-computers.md): Claude Code and open-source coding agents on a bot's cloud computer
- [agent-memory.md](agent-memory.md): memory systems, what a bot team needs, memory safety
- [agent-frameworks-and-built-ins.md](agent-frameworks-and-built-ins.md): frameworks and built-in features (LangChain, LangGraph, other SDKs, prompt caching)
- [similar-agent-products.md](similar-agent-products.md): how Manus, Devin, Claude Code/Cowork, OpenAI's agent, Jules, Lindy, Dust, n8n and others work

## What all four agree on

1. **Keep our own graph.** Every framework (Deep Agents, LangChain `create_agent`, OpenAI Agents SDK, Google ADK, Microsoft Agent Framework, CrewAI, Pydantic AI, smolagents, Claude Agent SDK) runs tools through its own executor, which would bypass BotDesk's approvals, risk classes, taint and organization ceiling. We copy their best patterns into our nodes instead.
2. **The gap is the agent's working memory, not its tools.** The strongest products share a few habits: a plan or notes file the agent keeps up to date, helpers that research in a clean context, compaction sized to the model, and a check before saying "done". BotDesk has the plan, compaction and loop guards, but not the rest.
3. **Bots must visibly get better.** The leaders turn corrections into readable changes (notes, skills, profiles) that a person reviews. BotDesk has memory, skills and 👍/👎, but nothing connects them yet.
4. **Safety stays BotDesk's strength.** Our fixed policy plus taint is stricter than most products. Keep it: every new capability goes through the one tool pipeline, and anything that acts without per-step approval (a coding agent, a helper) gets its limits set before it starts.

## Phase 1: quick wins (days each, no new ADR)

| # | What | What it gives the bots | Effort |
|---|---|---|---|
| 1 | Prompt caching for Anthropic (`cache_control`), and cached tokens priced on their own | Long prompts cost about a tenth to repeat; faster replies | S |
| 2 | Context limits from each model's window; on "request too long", compact and retry once | Small models (8k TPM on free Groq) stop failing; big models use their room | S–M |
| 3 | A check before "done": one cheap model call against a short rubric, one retry | Fewer wrong or half-done answers | S |
| 4 | Memory fixes: label recalled memories as data in the prompt, stop learning from the bot's own replies, keep mem0's history off disk, record where a memory came from, delete a bot's memories with the bot | Safer memory, and Forget really forgets | S |
| 5 | Richer approvals: deny with a note that reaches the bot, "reply with instructions", Approve/Deny links in reminder emails | The bot learns why, people answer faster | S–M |
| 6 | Re-read or search a tool result that was cut, through a no-side-effect node like `find_tools` | Big pages and logs stop being lost | S–M |

## Phase 2: the agent's mind (1–2 weeks each)

| # | What | Effort | Needs |
|---|---|---|---|
| 7 | Work notes per task, read at every start and on Continue, with a wrap-up turn near the step or time limit (roadmap item) | M | |
| 8 | Helpers: sub-agents of the same bot as child runs on the handoff machinery, read-only tools by default, up to 3 at once, each returning a short summary | M–L | ADR |
| 9 | Summarise during long runs, with approvals and denials copied from the database, not paraphrased by the model | M | |
| 10 | Memory evaluations on Postgres (updates, privacy, injection, dates), then BotDesk's own memory table: provenance, taint, validity windows, facts that replace older ones, hybrid search; mem0 retired | M | ADR |

## Phase 3: power tools and learning

| # | What | Effort | Needs |
|---|---|---|---|
| 11 | A **Coding agent** plugin for cloud bots: Claude Code (Anthropic keys) and Goose (any provider, Apache-2.0) run headless on the bot's computer in a git worktree, sandboxed, with turn, cost and time caps; starting it always asks a person (`spend`); a live card shows progress; it returns a summary, a diff in Files and the cost; pushing is a separate approved step. Each organization uses its own key (Anthropic's terms). | L | ADR; first check bubblewrap and detached processes on a real Orgo computer |
| 12 | Learning from corrections: a nightly pass turns 👎 notes, edits and denials into suggested changes to instructions, skills or memory, which an owner accepts or rejects. **Built as lessons** ([ADR 0062](../adr/0062-lessons-from-corrections.md)): asked in the chat right after the task instead of at night, one sentence instead of a change to the instructions | M | Done |
| 13 | Team memory and short profiles always in context; a digest of what each run did, with `memory.search` and `memory.save` tools; nightly consolidation | M | |
| 14 | Trajectory evaluations (agentevals or Pydantic Evals, both MIT) next to the real-model evals | S–M | |

## Not adopting

- Replacing the graph with any framework (bypasses approvals).
- The Claude Agent SDK as our runtime: Claude-only, proprietary, governed by Anthropic's Commercial Terms (Claude Code as a tool on the bot's computer is fine, item 11).
- LangSmith's self-hosted Agent Server: needs an Enterprise licence.
- `langgraph-supervisor`: archived on 2026-09-20.
- Letta, Zep or Graphiti as our memory: each needs its own server or a graph database; Zep's open-source edition is discontinued.
- Claude subscription logins for bots: not allowed for third-party products. A person may sign in to Claude Code themselves with their own subscription, but an unattended bot for a team must use an API key.

## Decisions for the owner

1. Approve the order: Phase 1, then 7–10, then 11–14.
2. Default coding agent: Goose for any provider, Claude Code when the organization has an Anthropic key.
3. Memory: retire mem0 for our own Postgres memory (four open questions at the end of [agent-memory.md](agent-memory.md)).
4. Later: approvals in Slack (large; the products that people love all meet people where they are).
