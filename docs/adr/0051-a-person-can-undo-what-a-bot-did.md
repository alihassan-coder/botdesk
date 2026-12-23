# ADR 0051: A person can undo what a bot did

Status: accepted, 2026-12-23. Built, on the server and in the web app; settings, bots and routines (below) aren't yet. **Off for files** (`Settings.undo_files`) since the second review: an undo could still lose what somebody uploads at that moment, or put in the storage by hand. Builds on [ADR 0041](0041-bots-prove-their-work-and-earn-trust.md) (receipts, earned trust) and [ADR 0004](0004-agent-runtime-and-safety.md) (tool records).

## Context

A bot that earned it does small things alone: labels, drafts, files. When one is wrong, a person has to find it in Gmail or Files and put it right by hand, or ask the bot, which costs a run and may go wrong again. So people keep saying "ask me first", and the bot never becomes useful on its own.

ADR 0041 already lists "undone" as a reason to lose trust. Nothing can set it.

## Decision

**What a bot did gets an Undo where people read about it, for as long as it can really be undone. BotDesk does it, not a model.**

### Which actions

- A tool says how it's undone (`ToolSpec.undo`), next to how it's confirmed (`confirm`). No `undo`, no button. BotDesk never guesses an opposite.
- An undo puts back **what was there before**, not the opposite of the action. "Add the label Customers" on a thread that had it already changes nothing, so its undo must change nothing. The tool therefore records what it really changed.
- An undo **never overwrites a person**. It first looks whether the thing is still as the bot left it. A draft you edited since stays, and the row says so: "This draft was edited since, so it stays."
- An undo **never destroys for good**. A draft goes to Gmail's Trash (its message is trashed; `drafts.delete` is never called), and a file the bot made is kept like any replaced file for 30 days. When BotDesk can't keep a copy of it, it isn't removed. There is no screen for kept files yet, so before a file the bot made goes away people are asked ("Remove report.md?"): the offer names those files (`removes`).
- The button is there **only when it can work**. A call that changed nothing, one whose old version couldn't be kept, one from before this release and one whose account is gone offer none.
- **The last change goes first.** When a bot changed the same file, email or draft twice, undoing the first change alone would put back what the second was built on, and the way back to the original would be lost. So the earlier one isn't undone yet: "The bot changed this again after that. Undo that first." Its button stays. One click on several goes newest first by itself. A tool says which place it changed (`ToolSpec.changed`), from the whole to the part: moving a thread to Trash goes before the label it got earlier, but a label and an archive have nothing to do with each other. That goes for one run; for files, for every bot and every run after it. A change a person made since is never in the way of this: it stays, and so does what's under it.
- First: Gmail labels added and removed, archiving, moving to Trash, drafts; files saved, changed and deleted. Then: settings, bots and routines a bot changed in BotDesk.
- Never: a sent email, a payment, a click on a website, a command on a computer, another company's MCP tools. The receipt says nothing about undoing those. The approval before them stays the protection.

### Files keep what they replaced

Saving, changing or deleting a file keeps the bytes that were there for 30 days, at most 30 per file, so a run that changes one file a dozen times can still be undone whole. They count towards the organization's storage, and the oldest go first when room is needed: keeping history never stops a bot from saving. In people's own storage (S3, R2, Cloudinary) an answer can get lost after the bytes were written: then the copy stays, listed, until the next try; and a version is only kept, and only put back, when it holds what the list says. So Undo never says "back the way it was" over other words. What an undo itself replaces is kept too, but pushes nothing out: it isn't counted among the 30, and it's the first to go when room is needed. Uploads by people are kept the same way when a bot replaces them. Whether a new file fits is decided without the history; when something can't be kept, the save goes ahead and no undo is offered. Only the Files plugin's own tools keep it, not a file a browser or a computer saved over.

### Who, and what happens then

- Whoever may decide this chat's approvals may undo (`approval_service.may_decide`): one rule for who has a say. A bot can't undo, and can't be talked into it by a page.
- One click undoes one row of the receipt; alike actions in one row go together, newest first. "2 of 14 stay: you changed them since."
- It goes through the account the action used, whatever the bot uses now. When that account was removed it can't be undone any more; another one is never used instead.
- It happens once. A second click, or a second person's, finds it undone, with who did it. After a crash in the middle it can be tried again: every undo is safe to repeat. When the app can't be reached, the button stays.
- The receipt's row says "Undone by Ali", also for everyone else in the chat, live. It keeps what it said before (`confirmed` and so on), because a row for several actions can be undone in part. When nothing was undone, because it changed since, the row says that one sentence and has no button any more. The same is on "While you were away".
- Not while the bot still works on the run: the bot's next step may build on it. For the same reason a run isn't taken up again after something it did was undone: Continue and Try again say "Something this bot did was undone, so it can't just go on. Tell it what to do now." A new message goes on instead, because that run reads the chat.
- The chat gets one line, "Ali undid: Draft saved for sara@acme.dev". The bots of the chat read it, so none builds on what's gone: as data, not as something Ali wrote, because what was undone can quote an email. It carries the taint of the run whose action it names.
- It counts as a denial of that kind of action (`trust_service.lost_trust`, reason `undone`): what the bot had earned for it is taken back, with the usual one line and "Give it back".

## Why not

- **Ask the bot to undo it.** It costs a run, needs the right tools, and a wrong bot is a bad judge of its own mistake.
- **Snapshots of everything.** Gmail isn't ours to snapshot, and restoring one would throw away what people did in between.
- **"Undo send" for emails.** Holding an email back for a few seconds only helps someone who is watching, and that person has just approved it.

## Consequences

- `tool_executions` gets who undid it, when, what came of it and the chat's line about it; a new table (`file_versions`) keeps replaced files. One migration.
- Plugin authors get two more optional functions: `undo`, with the same small context as `confirm`, but allowed to write, and `changed`, which only reads the call's result.
- Results of a few tools grow by what they really changed ("these 3 messages got the label"). What a bot did before that has no such note and can't be undone.
- Whether Gmail lets a draft's message be moved to Trash is from its docs, which name no limit; it hasn't been tried with a real account. If Gmail refuses, the draft stays and whoever pressed Undo is told why.
