# ADR 0056: Always allow, on your own computer

Status: accepted, 2026-12-25; built the same day. Builds on [ADR 0026](0026-always-allow-approval-rules.md) (approval rules) and [ADR 0033](0033-local-agents-on-the-desktop.md) (local agents). Changes ADR 0033: a local agent's question can now be approved with "Always allow".

## Context

A bot that works in a member's own Claude Code or Codex asks before every command, at every level below Full access. That was right as a start: a command on a real computer can do anything. But one job runs `npm test` ten times, so people clicked Approve ten times, or gave Full access. Neither is safe: people who approve everything stop reading.

"Always allow" (ADR 0026) already solves this for a bot's cloud computer. There a rule covers every command that starts with some words. On a person's own computer that's too wide: `git push`, `npm install` and `docker run` do very different things depending on what follows.

## Decision

**A person may always allow the command on the card, for that bot, in that AI tool, on that computer.**

1. **A rule is one of two things.**
   - A project's own script that tests, checks or builds it (`npm test`, `pnpm run lint`: the list of ADR 0041), also on chosen files inside the project. Any option that isn't known to be harmless asks again.
   - Any other command, **to the letter**.
2. **The card says which, and it can't be changed.** Nobody can widen `npm test` to `npm`. The server compares what was sent with what it offered.
3. **Some commands are never offered**, wherever the word stands in them: ones that run whatever they're given (`bash`, `python`, `npx`, `docker`), delete, send or publish (`rm`, `curl`, `git push`), hold a secret, write a file with `>`, or can mean something else next time (`$NAME`). The list errs on asking. AI tools wrap a command in a shell (`/bin/zsh -lc 'npm test'`), and only a system's own shell, written out exactly, is left out of that check: whatever else stands before the command would run too.
4. **The rule belongs to the computer** (`approval_rules.desktop_id`). Unlinking the computer deletes it. If someone else in the chat asks the same bot, it works on *their* computer, where the rule means nothing.
5. **Only the computer's owner can save it**, since only they can decide the approval.
6. **After outside text it asks anyway.** Once the bot has read a web page or an email in that run, its commands ask again, rule or not. A no then takes the rule back.
7. Everyone in the organization sees the rule on the bot's page, with the computer's name. Owners, admins and whoever saved it can remove it.

It needs no new desktop app: the server decides, as before.

## Known limits

- **A script does what the project says.** `npm test` runs what's in `package.json`, and at Autonomous the bot may edit that file without asking. So an always allowed script can run code the bot wrote. That's what running tests means, and why it stops after outside text: then the bot's edits ask too.
- **The folder isn't part of the rule.** Codex says in which folder a command runs, Claude Code doesn't. The bot works in the folder its owner chose.
- **File edits have no rule.** At Autonomous they don't ask, and they can be undone.
