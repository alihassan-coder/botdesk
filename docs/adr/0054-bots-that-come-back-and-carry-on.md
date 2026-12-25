# ADR 0054: Bots that come back by themselves and carry on until the work is done

Status: accepted, 2026-12-25. Adds to [ADR 0004](0004-agent-runtime-and-safety.md) (runs, limits, taint), [ADR 0013](0013-the-job-queue-lands.md) (jobs) and [ADR 0040](0040-local-turns-wait-and-resume.md) (local turns that wait).

## Context

A bot couldn't say "I'll check on Thursday" and do it: only a person could make something repeat, and nothing ran once. A long job stopped after 50 steps or 15 minutes and waited for somebody to press Continue. One approval nobody answered made a morning routine skip the next mornings, for up to 72 hours. And what angers people most about agents is "I'm working on it" when nothing runs. So whatever a bot promises has to be a real thing in BotDesk that people can see and cancel.

## Decision

### 1. Follow-ups

- **A follow-up is one time at which a bot comes back to the same chat by itself.** The bot sets it with a tool (`follow-ups.set`: when, on the person's clock; what to do then; one short line for people), and can list and cancel its own. A core plugin, on for every bot, existing ones too; the bot's Tools tab switches it off.
- **It fires like a routine.** A system message in the chat, then a run for the same person, in the budget, at the strictest of the security levels. One that came due while the server was down runs once when it's back.
- **Taint waits with it.** A follow-up set by a run that had read outside text starts its own run tainted. Its text is the bot's own note, and the model reads it as that, never as a person's message: words from an email can't become a clean order three days later.
- **Limits that end by themselves**, each refused with what to do instead: 5 minutes to 90 days ahead; at most 10 waiting in a chat and 30 for a bot; and a chain (a follow-up whose run sets the next one) ends at the date the person gave, or after 5 times without one (200 with one; 20 when the bot had read outside text before it set the end, since the date may then be an email's and not the person's). The last run is told it is the last, and tells people. A bot can't give itself a later end than the person gave.
- **It stops with everything it needs.** The person leaves, the bot is removed, taken out of the chat or has its follow-ups switched off, the chat is deleted: cancelled, with the reason. Over budget it's missed, says so in the chat, and its person can still run it.
- **"Nothing new" is quiet.** Watching a page would otherwise post the same message every day. A run that came back by itself may set its next check with `nothing_new` and end there: no message, and the line that started it goes too. The card says "Looked 3 times, nothing new" and when it looks next. Not when it changed something outside BotDesk, and not when a person asked: then it has to answer.
- **The bot may promise what it has set, and nothing else.** Its prompt says so only where it has the tool.
- **A handed-off task can't set one.** Its answer goes back to a teammate, who decides what comes next.

"Watch this price until Friday" and "work on this until the end of the month" need nothing more than this: a chain with an end.

### 2. Carrying on

- **A run at its limit goes on by itself** when its plan (`update_plan`) still has open steps and something got done since the round began: a step ticked off, or a call that changed something. Reading alone doesn't count. At most 3 more rounds, each with the server's steps and time again; the chat says "Still working: round 2 of 4", with no button.
- **It doesn't** when a person gave the bot its own step or time limit, over budget, when its last 3 calls failed, or when the whole run has worked for four times its time limit (each pause for an approval starts the clock again, so the total is counted). Stop works in every round. After the last round it answers with what it has and offers Continue, as before. Continue gives one more round, not four, wherever the run had stopped.
- **One setting per bot**, "When a long task reaches its limit": keep going (the default), or stop and offer Continue.

### 3. Old questions don't block a routine

- **A routine runs again though its last run waits for an approval.** Each question can still be answered, and approving Monday's does Monday's work. At most the two newest stay open beside the new run: the oldest closes as expired, with "The routine ran again meanwhile, so this older question was closed", and its run ends told no.
- **A run still at work, or one somebody has to check, does hold it up**, and the routine's page says which.
- **A bot that works through a local agent** does one thing at a time in a chat, so its open question holds the next run for up to 12 hours, then gives way.

## Why not

- **Let bots make routines.** A routine has no end, and belongs to the person who made it. A chain has an end from its first day.
- **Sleep inside the run.** A run that waits three days holds an old prompt, an old model and an old view of the world. A new run reads the chat as it is then.
- **Rounds without a limit.** The plan is the bot's own claim that there's work left; the budget may be large. Four rounds are up to an hour.
- **Count reading as progress.** A bot can read for ever. One that reads a lot can still tick off its steps, and is told so.

## Left out

- Conditions BotDesk checks by itself ("when Sara replies"): the bot looks, at the times it set. The Gmail trigger is there for "at once".
- Changing a follow-up's time by hand: cancel it, or ask the bot.
- Carrying on for local agents: their turns have their own limit (ADR 0040).

## Consequences

- A person who writes while a bot is in a later round waits longer for their own answer, unless they press Send now or Stop.
- A bot with many tools gets three more, so some bots pass the 40 at which tools go on demand (ADR 0024).
- Migration `6b1f4d8e2a57`: the table `follow_ups`; `runs.follow_up_id`, `quiet`, `round`, `round_progress` and `worked_seconds`; `bots.carries_on`; and the Follow-ups plugin switched on for every bot.
