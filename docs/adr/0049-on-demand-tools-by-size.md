# ADR 0049: On-demand tools go by the tools' size, too

Status: accepted, 2026-12-23. Changes when [ADR 0024](0024-on-demand-tools.md) applies (its points 1 and 2); the rest of it stands.

## Context

A bot got its tools on demand from 41 tools on. The number says little: 12 tools of an MCP server with long manuals can take 12,000 tokens, more than 40 plain ones. They went with every step, paid for by the person whose key it is, and on a model that reads 32,000 tokens they left little room for the work. Above 40 tools, up to 60 went along however big they were.

## Decision

1. **Tools come on demand when there are more than 40 (50 since [ADR 0059](0059-fifty-tools-before-they-come-on-demand.md)), or when the apps' tools take more than a tenth of what the bot's model reads at once, and never more than 20,000 tokens.** The core plugins' tools don't count for the size: they always come. A bot with only those has nothing to look up.
2. **The same limit holds for what goes along on demand:** at most half of it for the tools the bot used most, and a search adds as many of its best matches as fit in the other half, always at least one. When found tools don't all fit, the oldest make room, as before.
3. **A tool's size** is its definition's JSON at 4 characters a token, the figure the Tools tab already shows.
4. **What a model reads** comes from its provider's model list. For OpenRouter and custom servers a run fetches that list when nobody has since the server started; for the others it uses the list if it's there. Nobody says (OpenAI never does): 128,000.
5. **The limit is set at a run's first step and kept,** so the tools don't change under the provider's cache (ADR 0050), also when the backup model takes over. A search still changes them, one of the changes ADR 0050 means to allow (results cut short and pictures leaving the prompt are the others in a run): the next step is paid for in full, and Claude's thinking from before it is left out.

## Why not

- **Only a share of the window.** A tenth of 1,000,000 tokens is 100,000, paid for at every step.
- **Limit the core tools as well.** They're what most jobs need, and a bot that has to look up how to read a file wastes a step each time.
- **Count with each provider's tokenizer.** One more request or library for each, for a limit that is a round number anyway.

## Consequences

- A bot with a few big tools may need one more step (`find_tools`) for something its message didn't name.
- The Tools tab goes by the model picked for the bot. With "Default model", or a list nobody fetched yet, it says what holds for 128,000 tokens, and a run may decide otherwise.
- A local agent's turn has no model BotDesk knows: 128,000 as well.
