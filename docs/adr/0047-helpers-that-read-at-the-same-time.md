# ADR 0047: Helpers: a bot sends out up to four readers at once

Status: accepted, 2026-12-23. Builds on [ADR 0004](0004-agent-runtime-and-safety.md) (one graph, one tool pipeline, taint), [ADR 0037](0037-opening-addresses-a-bot-was-given.md) and [0038](0038-bots-search-and-read-the-web.md) (addresses, reading the web), [ADR 0041](0041-bots-prove-their-work-and-earn-trust.md) (receipts). Not a [handoff](0014-handoffs-and-tasks.md).

## Context

"Compare the five best accounting tools for a bakery in the UK, with prices" takes twenty pages. One bot reading them one after another is slow, and every page stays in its context until the run is too big or out of steps. People split such work between assistants who each bring back half a page.

## Decision

### 1. One tool of the Web plugin, `web.helpers`

The bot gives 2 to 4 **helpers** each a short name for people to see and a task that stands on its own. It gets back what each one found, and writes the answer. In the Web plugin, so every bot has it already and switching Web off takes it away. The bot decides when to use it from the tool's description, which says what it costs and when not to; at least two parts is the rule that keeps it off small questions. `/research` always uses it.

A helper is the bot itself at work: its requester, key, budget and security level, without its instructions, memories or chat. It can only read. It gets the bot's tools of risk `read` (web, files, connected apps), never Team, Browser, Computer or Platform, nor `web.helpers`. Each call is decided by the policy as the bot's own would be; one that would ask a person is refused, because a helper can't ask. A bot whose answer was sent back by a check (ADR 0041) corrects its words and sends out nobody.

### 2. LangGraph does the fan-out; the helper's loop is ours

`start_helpers` returns one `Send("helper", job)` for each, they run side by side in one step of the run's graph, and `helpers_done` joins them. LangGraph saves each finished `Send` by itself, so after a restart only the unfinished helpers start again, and nobody pays twice for the others. Stop cancels the run's task, and with it all of them.

- **Not `create_agent`** (LangChain 1.5) for the helper: its loop is twenty lines, and everything around it here must be BotDesk's own: model calls through `ask_model` (budget before each, usage recorded even when cut off, refusals, too big) and tools through the pipeline (policy, taint, record, at most once). As middleware that would be more code than the loop it saves, with two agent loops to keep right.
- **Not a subgraph with its own checkpoints:** it would save half a helper's work, a few cents, for a write to the database at every step of each.
- **Not child runs** (as handoffs are): those are messages in the chat, one at a time, by bots that may act.

### 3. What comes back is outside text

A finding is labelled like a page and taints the run. Helpers start with only the addresses in their task that the bot was given; what they open of those counts toward the run's 20 (ADR 0037), shared out equally. Any address in a report that the helper wasn't itself given by a person or the open web is taken out, so the bot can treat the rest as given. Each lookup is recorded on the run (`tool_executions.helper_of`), so the receipt counts pages really read; a report proves nothing by itself.

### 4. Limits

4 at once, 8 a reply. Each: 6 model calls, 3 minutes (never past the run's own time), 3 lookups at once, and a report of 2,500 characters. Its last call has no tools: it can only report what it has. The last quarter of its time is kept for that report: a lookup still going on by then is ended, and the helper is told. One that fails or runs out costs its own part, and the bot is told why. Helpers don't use the bot's steps; their tokens count in usage and the budget like any others.

### 5. The smaller model of the same provider, where the step down is plain

Claude Sonnet, Opus, Fable and Mythos → Haiku; GPT-6 Sol, Terra and Astra → Luna; the same through OpenRouter (`model_providers/smaller.py`). They cost a tenth and already do BotDesk's web searches. Anything else, and any account that can't use the small one, reads with the bot's own model. A brief trouble (a rate limit, the provider's own error, a dropped connection) is no reason to pay ten times as much: the small one is asked once more first.

### 6. People see it happen

One line in the reply, "Reading with 4 helpers", with what each looks for and is reading now (`helpers_updated` events), folded to "Read 9 pages with 4 helpers" when done. A helper's lookups aren't lines of the bot's own.

Local agents aren't offered the tool: they have helpers of their own.

## Consequences

- Big questions are quicker, and the bot's context holds four short reports instead of twenty pages.
- They cost more than one reader: every helper reads its own instructions and pages. The scored jobs hold one question that must use helpers and one that must not.
- A helper that a restart cut off starts from nothing, and may open its share of addresses again.
- Each model call is held to what is left of the budget, but calls going at the same moment don't see each other: near its end, a budget can be passed by up to four small calls.
- A key with a low limit per minute (free tiers) may turn some of the four away. Those parts come back empty, and the bot is told.
