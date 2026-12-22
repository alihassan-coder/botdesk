# ADR 0040: A local turn waits and carries on, instead of failing

Status: accepted, 2026-12-22. Builds on [ADR 0033](0033-local-agents-on-the-desktop.md) and [ADR 0036](0036-local-agents-use-botdesks-tools.md). Details: "Waiting and resuming" in the [local agents tools contract](../architecture/local-agents-tools-contract.md).

## Context

BotDesk's promise is work that finishes while people are away. Three ordinary things break it today when a bot works on someone's own plan:

- The plan's limit is reached. Claude Code and Codex stop, and we show a failure.
- The computer is asleep or off when a routine starts. The turn expires after five minutes.
- The computer falls asleep, or loses its connection, in the middle. The turn fails after two minutes.

Users of every agent product name plan limits and skipped jobs as their biggest frustration (October to December 2026). Both agents say in a machine-readable way that a limit was reached and when it resets, and both can continue a session.

## Decision

**The turn stays open and waits. The run stays `waiting_desktop`.**

- **Limit reached:** the turn waits until the reset time, then goes back in the queue and continues the same agent session.
- **Computer away:** a turn nobody has taken waits up to a day when the bot has no backup model. With a backup, the backup still takes over after five minutes.
- **Contact lost:** the turn is `interrupted`, not failed. If the same agent process comes back, it carries on. If the app was restarted, the turn is taken again and continues the session.
- People see one calm line that says why it waits and until when, with **Use another model** and **Stop**.
- While a turn is working, the desktop app keeps the computer from going to sleep by itself (Electron's `powerSaveBlocker`).

- **Only working time counts** towards a turn's hour. Waiting for an approval, a teammate, a plan or a sleeping computer stops the clock. An approval of a local turn lasts as long as any other bot's. When one waits longer than a few minutes, the app ends the agent's process and continues the session once a person has decided.
- **New messages really wait.** While a bot's local turn in a chat is open, no other run of that bot starts there. When the turn ends, one run answers everything written since.
- **It doesn't eat someone's plan.** After it has continued twice because of a limit, it asks before it takes a third window: "This has used your Claude limit 3 times. Carry on when it resets?"

**Nothing is ever repeated blindly.** A turn goes on only by continuing the agent's own session, which holds what it already did. Without a session to continue, it starts again only if it had done nothing but read. Otherwise it stops and says what it had done. BotDesk's own record of the tool calls goes into the resumed prompt, with those whose answer never reached the agent marked "done" or "unknown", because the agent's session doesn't have them.

## Why not

- **A new run status.** The run waits for the same thing as before, the local turn, so everything that knows `waiting_desktop` keeps working.
- **A second turn for the same run.** One turn per run is what makes handing over safe to repeat.
- **Switching to another plan automatically.** Another agent spends another allowance and doesn't know what the first one did. The person chooses it with one click, or sets a backup model.

## Consequences

- A chat can hold a waiting turn for hours. New messages there wait behind it, so the line and its Stop button must be easy to see.
- A routine whose last run still waits doesn't start another one.
