# ADR 0042: A local agent that has read the computer asks before it opens a web address

Status: accepted, 2026-12-22. Adds to [ADR 0033](0033-local-agents-on-the-desktop.md) and [ADR 0004](0004-agent-runtime-and-safety.md) §5 (outside text).

## Context

A local agent works on a member's own computer. Reading is allowed at every level, and so was its first web address: a run counts as having read outside text only after a fetch. So a hostile text in a project (a README, an issue, a dependency) could tell the agent to read a private file and then open `https://somewhere.example/?d=<what it read>`. Both steps were allowed without asking, at every security level. The same worked for a member who may edit a shared bot's instructions. Found in our own design review on 2026-12-22; we know of no use of it.

## Decision

- Once the agent has read something on the computer (a file, a search in files, a command's output, or an answer from another of its tools), opening a web address asks its owner, in Ask before acting and Autonomous. Full access doesn't ask, as its owner chose (ADR 0030).
- A session that continues in the chat's next turn still knows what it read, so it still asks.
- Reading files doesn't make the run "tainted": the agent's edits stay on the computer and are judged as before.
- The card says why it asks: "it has read files or a command's output on this computer, and opening a web address could send them out".

## Why not

- **Ask before every read.** A coding agent reads dozens of files in a turn; people would stop reading the cards.
- **Only for files outside the bot's folder.** A project's own `.env` is inside it.
- **Ask before every fetch.** Research that never touches files doesn't need it.
- **Look for secrets in the address.** Text can be encoded in a hundred ways.

## Consequences

- An agent that works with files and the web asks more often. A later decision (addresses a run was given) will let through the ones a search or a person gave it.
- A command that reaches the internet by itself (`curl`, `git push`) already asked, as every command does below Full access.
- A tool the person allowed in the agent's own settings never reaches BotDesk, so this can't cover it. Codex's web search is the exception (2026-12-23): set to "live" it opens pages without asking, so BotDesk's turns get its default, OpenAI's saved copy of the web, or none if the person switched it off.
- `local_turns.has_read` (new column). Older turns with steps count as having read.
- What was read follows the work: to a teammate it hands off to or mentions, and back. Those ask too. Whatever could carry it out is that person's to allow, also where the bot would have asked anyone in the chat: a teammate can't know what of theirs is in there (2026-12-23).
- It ends with the next message. The agent's reply is in the chat for everyone there, so what a person then asks another bot to do with it is that person's own request, judged as usual. Only the choice of who may check the work looks further back, to the chat's latest `/new` ([ADR 0041](0041-bots-prove-their-work-and-earn-trust.md)): a check is BotDesk's doing, not that person's request (2026-12-23).
