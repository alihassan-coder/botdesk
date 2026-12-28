# ADR 0062: A bot learns from being corrected, after a person's yes

Status: accepted, 2026-12-26. Adds to [ADR 0041](0041-bots-prove-their-work-and-earn-trust.md) (decisions as a record), [ADR 0045](0045-learning-after-outside-text.md) (after outside text, the person's own words only) and [ADR 0050](0050-a-run-only-adds-to-its-prompt.md) (where things stand in the prompt).

## Context

People change a bot's email before it goes out, refuse an action and say why, or undo what it did. The bot then did it their way once, and made the same mistake the next day: the correction stayed in that chat. Memory (mem0) keeps facts it finds in messages, not what people did to the bot's work, and nobody sees it happen. Changing the bot's instructions helps, but nobody stops to do that after fixing a discount in an email.

## Decision

**When a person corrected a bot, it asks them once, in the chat: "Should I always do it like this?", with the exact sentence it would keep.** After a yes it works that way from its next task on. The word is **lesson**.

1. **Plain code finds the corrections, from what is recorded anyway:** an approval changed before it was approved, a no with a note, an undo by a person. A person who tells the bot outright ("from now on…") counts too: the bot passes their words on with a small tool, and BotDesk checks that the person really wrote them in this task. A run nobody corrected does no work and costs nothing.
2. **One small model call writes the sentence, after the run has ended,** with the organization's key, never a member's, and the small model the helpers use (ADR 0047). It may say there's nothing to learn, and is told that this is the usual answer. Of what it writes only the first sentence is taken, whole. A sentence ends at `.`, `!` or `?` before a space and a capital letter; where that isn't sure ("excl. VAT"), all of it is asked about, and what's too long isn't asked about at all.
3. **After outside text it reads only the person's side.** When the run had read an email, a page or a file, the call gets the words the person typed or put into the action, not what the bot had written or read, and not text they only moved. What they changed is held against everything the action had before, in any field, and what was there is left out: of a word, or of a text without spaces, only the characters that changed remain (a number stays whole, "10" isn't "10,000"). When that says too little to make a sentence of, nobody is asked. So "25%" changed to "10%" teaches nothing after an email was read; a no with a note, or "from now on…", does. What the action was is said in BotDesk's own words: a page names its buttons, and an MCP server, somebody's API and a local agent name their tools and fields, so of those the call hears only what kind of action it was. An undo alone then teaches nothing.
4. **Nothing is learned without a yes.** The person reads the sentence, may change it, or says "Just this once". At most one question per run and three a day for a bot. What was turned down isn't suggested again after another edit, refusal or undo; what somebody says outright is always asked about, since a no to one time isn't a no to always. One that says something else than a kept lesson about the same thing shows both, and takes its place, also when they differ in one word ("in English", "in German"). When the model names neither, plain code looks: of two lessons that share most of what they're about, a person sees both before the second is kept. A kept lesson is only called repeated when the model says so, or the words are the same. Lessons that replaced each other are one line, of which only one is kept for everyone and one for a person's own chats. So putting one back removes the one that stands there, and says so first. A yes counts for the words the person read: if the one it replaces was reworded meanwhile, they're shown it and asked again.
5. **Whoever corrected the bot decides, for their own chats with it.** For everyone only if they may change the bot's instructions, and the card says in words which it is. The default is their own chats; in a group it's everyone, since a lesson of one's own does nothing there. Someone's own lesson never removes one for everyone: both are read, and theirs counts in their chats. Nobody else sees it.
6. **Kept lessons are in every prompt, below the bot's instructions,** with the words that they never allow anything the bot may not do. Policy, approvals and security levels don't read them. There are two rooms, 12 lessons and 1,200 characters for everyone's, 8 and 800 for each person's own, so that nobody's own lessons keep the team from teaching the bot something, or the other way round. When one is full, the bot asks which of those it can forget. Local agents get them too, and so do the AI that checks a bot's answer and the one that gives a second opinion on an approval (ADR 0041), or they would call "at most 10%" a mistake.
7. **The bot's page shows all of it:** each sentence, who taught it and when, change, remove, put back for 30 days. And whether it helps: "Corrected 6 of 20 actions in its first month, 1 of 18 in the last 30 days", only from 10 actions on, and no score. What counts is what a person was asked about or undid, and what surely changed something they could have corrected: outside BotDesk, or inside it when it can be undone, as a saved file can. A page that was only opened doesn't count, whatever the record calls it. So the number is never better than it is. A lesson the bot is corrected for again is marked "Didn't stick", with a way to reword it.
8. **A member who leaves takes their own lessons along.** What they taught for everyone stays.

## Why not

- **Learn silently, as memory does.** A lesson changes what a bot does, for everyone perhaps. One wrong sentence nobody saw is worse than one question.
- **Let the bot rewrite its instructions.** People wrote those; a list of single sentences can be read, and each can be taken back.
- **A nightly pass over all chats** (planned in the [research plan](../research/agent-next-level-plan.md), row 12). It costs money on days nothing happened, and asks about something people have forgotten.
- **Put lessons into memory.** Memory is searched, so a lesson would be there only when a message resembles it. "At most 10% off" has to be there every time.
- **Use the person's own key for the call.** What it writes may serve the whole team.
- **Always ask for everyone.** One person's taste would become how the bot works for others.

## Left out

- Lessons from what people say in chats without the bot passing it on, lessons shared between bots, and skills that change themselves.
- Typing "yes" under the card: only its buttons answer.

## Consequences

- One system message more in a chat after some corrected tasks, and a small call each time (shown in Usage as part of the bot's spending).
- A bot can still ignore a sentence in its prompt. "Didn't stick" and the numbers are there to show that, and a limit that must hold belongs in the bot's settings, not in a lesson.
- Teaching for everyone changes the start of the bot's prompt, so its next task pays for it in full once (ADR 0050).
- A bot that reads mail learns little from edits, and mostly from notes and from what people tell it. Better that than a lesson an email worded.
- Two lessons that only look like rivals ("Keep emails under 100 words", "Keep reports under 100 words") are shown as if the second took the place of the first. "Keep both" on the card says that they aren't: the first one stays, and from then on neither has to do with the other. Only the question offers it. Putting back one that was replaced still replaces, since others may have been suggested against it.
- The three questions a day also cover "from now on…", so a fourth is answered with: put it in the instructions.
- Migration `7d2c5e9b1a43`: the table `lessons`.
