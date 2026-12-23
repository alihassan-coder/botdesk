# ADR 0040: A local turn waits and carries on, instead of failing

Status: accepted, 2026-12-22; built 2026-12-23, with the rules below made exact. Builds on [ADR 0033](0033-local-agents-on-the-desktop.md) and [ADR 0036](0036-local-agents-use-botdesks-tools.md). Details: "Waiting and resuming" in the [local agents tools contract](../architecture/local-agents-tools-contract.md).

## Context

BotDesk's promise is work that finishes while people are away. Three ordinary things break it today when a bot works on someone's own plan:

- The plan's limit is reached. Claude Code and Codex stop, and we show a failure.
- The computer is asleep or off when a routine starts. The turn expires after five minutes.
- The computer falls asleep, or loses its connection, in the middle. The turn fails after two minutes.

Users of every agent product name plan limits and skipped jobs as their biggest frustration (October to December 2026). Both agents say in a machine-readable way that a limit was reached and when it resets, and both can continue a session.

## Decision

**The turn stays open and waits. The run stays `waiting_desktop`.**

- **Limit reached:** the turn waits until the reset time, then goes back in the queue and continues the same agent session. When the agent didn't say when that is, people read that it isn't known, and the turn tries every hour for a day.
- **Computer away:** a turn nobody has taken waits up to a day when the bot has no backup model. With a backup, the backup still takes over after five minutes.
- **Contact lost:** the turn is `interrupted`, not failed. If the same agent process comes back, it carries on. If the app was restarted, the turn is taken again and continues the session.
- People see one calm line that says why it waits and until when, with **Use another model** and **Stop**.
- While a turn is working, the desktop app keeps the computer from going to sleep by itself (Electron's `powerSaveBlocker`).

- **Only working time counts** towards a turn's hour. Waiting for an approval, a teammate, a plan or a sleeping computer stops the clock. An approval of a local turn lasts as long as any other bot's. When one waits longer than a few minutes, the app ends the agent's process and continues the session once a person has decided.
- **New messages really wait.** While a bot's local turn in a chat is open, no other run of that bot starts there. When the turn ends, one run answers everything written since.
- **It doesn't eat someone's plan.** After it has continued twice because of a limit, it asks before it takes a third window: "This has used your Claude limit 3 times. Carry on when it resets?" An agent that only hears again and again that the limit is still reached is started less and less often, at most once an hour.
- **It works for someone who is there.** When whoever asked leaves the chat or the organization, their open turns there stop, and the chat says why. No other model carries on in their name.

**Nothing is ever repeated blindly.** A turn goes on only by continuing the agent's own session, which holds what it already did.

- Without a session it starts again only when it's certain that nothing had changed: its app was never heard from, or it met a limit after its last step had reached us and had only read. An agent that was cut off without a session isn't started again, even when we only know of reads: its last steps may never have reached us. The turn fails and says to check.
- BotDesk's own record goes into the resumed prompt: the tool calls whose answer the agent may not have, marked "done", "failed", "not allowed" or "not known", and what people answered meanwhile. The agent's session doesn't have them.
- A model doesn't always do as its prompt says. So the server also answers from the record, once, when the resumed agent makes the same call as before.

## Why not

- **A new run status.** The run waits for the same thing as before, the local turn, so everything that knows `waiting_desktop` keeps working.
- **A second turn for the same run.** One turn per run is what makes handing over safe to repeat.
- **Switching to another plan automatically.** Another agent spends another allowance and doesn't know what the first one did. The person chooses it with one click, or sets a backup model.

## Consequences

- A chat can hold a waiting turn for hours. New messages there wait behind it, so the line and its Stop button must be easy to see.
- A routine whose last run still waits doesn't start another one.
- The app says which turns it has an agent for each time it asks for work. That is how the server knows an agent is gone, without waiting for silence, and how it knows an app from before this ADR, which it treats as before.
