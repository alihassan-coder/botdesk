# ADR 0065: A bot offers to do by itself what you keep asking for

Status: accepted, 2026-12-26. The other half of [ADR 0062](0062-lessons-from-corrections.md): there a bot learns how you want something, here that you always want it. A yes makes a routine, which is unchanged.

## Context

Somebody writes "Summarise yesterday's new emails" to their bot every morning at nine. BotDesk has routines for this, but they have to think of it, open a form and write it all down. Most people never do. The bot has everything the form asks for: the words, the hour, the days, and that it went well.

## Decision

**When a person asked one bot for the same thing at the same time on a few days, the bot offers, once, to do it by itself.** The card says what it noticed, asks, and shows the exact words it would work from: "You asked this on Wednesday, Thursday and today, at about 9 AM. Should I do it by myself every weekday at 9 AM?" Yes, Change it first (the routine form, filled in), No thanks. The word is **offer**.

1. **Plain code finds it, and no model.** At the end of a run that a person's message started, in their own chat with the bot, BotDesk reads what that person wrote there in the last 35 days: one indexed query. Runs of routines, events, teammates and groups ask nothing. A failure is logged and doesn't touch the run.
2. **The same request is the same words,** give or take a typo, "please", a greeting, an article, or a part of the sentence that moved to the front. Another number, date, name, address or link makes it another request, and a message that names one date or points back ("like last time") is never one. It has 4 words to 400 characters, no file and no slash command. When in doubt, nobody is asked.
3. **A rhythm is three of the last four working days or days, or the same weekday three weeks running,** at most three hours apart by the clock where the person is. The routine gets the earliest of these times, rounded down to the half hour, so that it's done when they would have asked. Without a time zone there's no offer. Asked again within half an hour counts as one time.
4. **It has to have gone well.** Every one of these runs ended, none stopped at a limit, and nobody undid what one did. At least two of the messages began something new, instead of being one more line in a conversation.
5. **The routine works from the person's last message, letter for letter.** Nothing a bot, an email or a page wrote gets into it, and nobody rewrites it.
6. **It's rare.** One offer a week, and one that waits for an answer, per person and bot. The same request is never offered twice, whatever the answer was. No offer when a routine of theirs with this bot does it, switched on or off, or a follow-up waits for it. After two times no in a row, none for 30 days, from any bot of the organization.
7. **A yes makes the routine the way the form does,** as that person and with every check, and pressed twice it makes one. If they made it by hand meanwhile, the card says so and makes nothing. A no can be taken back on the card. Only the person who asked sees the offer.
8. **The card says what stays true for this bot:** how much it may do without asking, and that a bot on a local agent can only start while that computer is on.

## Why not

- **An AI that guesses habits.** It would cost something after every run of everybody, and offer things nobody asked for. Counting what a person wrote can be explained in one sentence, and the card is that sentence.
- **Make the routine without asking.** A bot that starts by itself spends money and may send things. That is a person's decision.
- **A page of suggestions.** Nobody opens it. The moment to ask is right after the third time.
- **Once a month.** Three times are a quarter of a year of messages, and "the last Friday" and "the 30th" look the same until then.
- **Let the bot put it better.** Then the person approves a sentence they didn't write, for something that worked with theirs.

## Consequences

- It misses more than it finds: "my mails, please" and "anything new in the inbox?" are two requests here. That's the side to be wrong on.
- Two names in small letters that are a typo apart ("marina", "martina") count as one, and working days are Monday to Friday everywhere. The words and the days are on the card.
- One more query after each answer in a person's own chat with a bot, and two small ones when there's a rhythm.
- Once a chat can begin in Slack (ADR 0063), it gets no offers: there's no card to answer there.
- With a worker that sleeps ([ADR 0061](0061-a-server-that-sleeps.md)), the yes wakes it like any new routine, and it sets its alarm anew.
- Migration `a3f6d8b20c71`: the table `offers`. A row goes with its person, bot or organization, and when the person leaves.
