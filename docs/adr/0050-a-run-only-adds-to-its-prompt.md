# ADR 0050: A run only adds to its prompt

Status: accepted, 2026-12-23. Settles where things stand in a bot's prompt, which earlier ADRs left to the code.

## Context

A run sends its whole prompt again at every step, and people pay for it with their own key. Every provider BotDesk knows charges a tenth or less for the start of a prompt it has just read, but only up to the first thing that changed. BotDesk's prompt changed near its start: the clock (every five minutes), the memories and the chat's summary were part of the instructions, so everything after them was paid for in full again at the next message, and in the middle of a long run.

Since Claude 5.5 it is more than money. Claude's thinking before a tool call is sent back with the tool's answer, sealed to the exact prompt it was written after. Claude Sonnet and Opus 5.6 refuse the whole request when that prompt changed ([prefix checks](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks)): a run that crossed a five-minute mark could fail.

## Decision

**What one step sent, the next step begins with, exactly.** News goes at the end, never into what was sent.

1. **Order by how long a part stays the same:** tools and the bot's instructions (skills, teammates and the kind of chat included), the chat's summary, the chat, then one note from BotDesk right before the message being answered: the time, what the bot remembers, who handed it a task. Then what the run does.
2. **The time is told once.** When five minutes have passed since, a note at the end tells the new one.
3. **Old tool results are cut in one go** when a long run passes its budget, not one more at each step.
4. **Providers that want to be asked are asked** (`model_providers/prompt_cache.py`): Anthropic, and Claude through OpenRouter, get at most three cache marks (the instructions, the settled chat, the end of the prompt); OpenAI gets one key for each bot. A prompt that is sent once (a summary, a check) isn't kept: with Anthropic that costs a quarter more.
5. **Some changes are meant**: a tool the bot looked up, an edit to the bot while it works, results cut short, a picture that leaves the prompt because newer ones came. A sealed thought from before the change is then left out, and the run goes on. Anthropic does that itself when the request says so, and every request to it does. OpenRouter has no way to say it, so BotDesk leaves the thought out itself: with each answer it keeps a hash of the tools and messages it was asked with, and sends the thinking back only while they are the same (`OpenRouterChat`). Other models through OpenRouter always get theirs back: it isn't sealed to the prompt, and Gemini refuses a request without it.

## Why not

- **The one-hour cache.** Writing it costs twice the input price instead of 1.25 times, and every read of the five-minute one starts its time again.
- **Give the bot the time through a tool.** A step more for a thing nearly every request needs.
- **Leave out Claude's thinking.** It is what keeps a long job on course.

## Consequences

- A run of ten steps costs about 70% less than without a cache with Claude Sonnet 5.6, 75% when the bot was used minutes before. That is a calculation (`tests/usage/test_prompt_caching.py`), from the providers' prices and an assumed size; Usage shows what really happened.
- Anything new for the prompt goes where it belongs by how often it changes. `tests/runs/test_append_only_prompt.py` fails when a step doesn't begin with the one before.
- Each time a bot looks up a tool (`find_tools`), the tool list changes and the next step is paid for in full. Results cut short, and a picture making room for a newer one, are paid for again from that place on.
- With summaries turned off, the chat a run reads starts one message later each time, so only the instructions are shared from one message to the next.
