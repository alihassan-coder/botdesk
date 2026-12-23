# ADR 0051: A person can undo what a bot did

Status: accepted, 2026-12-23; not built yet. Builds on [ADR 0041](0041-bots-prove-their-work-and-earn-trust.md) (receipts, earned trust) and [ADR 0004](0004-agent-runtime-and-safety.md) (tool records).

## Context

A bot that earned it does small things alone: labels, drafts, files. When one is wrong, a person has to find it in Gmail or Files and put it right by hand, or ask the bot, which costs a run and may go wrong again. So people keep saying "ask me first", and the bot never becomes useful on its own.

ADR 0041 already lists "undone" as a reason to lose trust. Nothing can set it.

## Decision

**What a bot did gets an Undo where people read about it, for as long as it can really be undone. BotDesk does it, not a model.**

### Which actions

- A tool says how it's undone (`ToolSpec.undo`), next to how it's confirmed (`confirm`). No `undo`, no button. BotDesk never guesses an opposite.
- An undo puts back **what was there before**, not the opposite of the action. "Add the label Customers" on a thread that had it already changes nothing, so its undo must change nothing. The tool therefore records what it really changed.
- An undo **never overwrites a person**. It first looks whether the thing is still as the bot left it. A draft you edited since stays, and the button says so: "You've changed this draft since, so it stays."
- First: Gmail labels added and removed, archiving, moving to Trash, drafts; files saved, changed and deleted. Then: settings, bots and routines a bot changed in BotDesk.
- Never: a sent email, a payment, a click on a website, a command on a computer, another company's MCP tools. The receipt says nothing about undoing those. The approval before them stays the protection.

### Files keep what they replaced

Saving, changing or deleting a file keeps the bytes that were there for 30 days, at most 10 per file. They count towards the organization's storage, and the oldest go first when room is needed: keeping history never stops a bot from saving. Uploads by people are kept the same way when a bot replaces them.

### Who, and what happens then

- Whoever may decide this chat's approvals may undo (`approval_service.may_decide`): one rule for who has a say. A bot can't undo, and can't be talked into it by a page.
- One click undoes one row of the receipt; alike actions in one row go together, newest first. "2 of 14 stay: you changed them since."
- It happens once. A second click, or a second person's, finds it undone. After a crash in the middle it can be tried again: every undo is safe to repeat.
- The receipt's row turns into "Undone by Ali", also for everyone else in the chat, live. The same button is on "While you were away".
- The chat gets one line, "Ali undid: Draft saved for sara@acme.dev". The bot reads it like any message, so it doesn't build on what's gone.
- It counts as a denial of that kind of action (`trust_service.lost_trust`, reason `undone`): what the bot had earned for it is taken back, with the usual one line and "Give it back".

## Why not

- **Ask the bot to undo it.** It costs a run, needs the right tools, and a wrong bot is a bad judge of its own mistake.
- **Snapshots of everything.** Gmail isn't ours to snapshot, and restoring one would throw away what people did in between.
- **"Undo send" for emails.** Holding an email back for a few seconds only helps someone who is watching, and that person has just approved it.

## Consequences

- `tool_executions` gets who undid it, when and what came of it; a new table keeps replaced files. One migration.
- Plugin authors get one more optional function, with the same small context as `confirm`, but allowed to write.
- Results of a few tools grow by what they really changed ("these 3 messages got the label").
