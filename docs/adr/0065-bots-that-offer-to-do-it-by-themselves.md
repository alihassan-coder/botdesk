# ADR 0065: A bot offers to do by itself what you keep asking for

Status: accepted, 2026-12-26. The other half of [ADR 0062](0062-lessons-from-corrections.md): there a bot learns how you want something, here that you always want it. A yes makes a routine, which is unchanged.

## Context

Somebody writes "Summarise yesterday's new emails" to their bot every morning at nine. BotDesk has routines for this, but they have to think of it, open a form and write it all down. Most people never do. The bot has everything the form asks for: the words, the hour, the days, and that it went well.

## Decision

**When a person asked one bot for the same thing at the same time on a few days, the bot offers, once, to do it by itself.** The card says what it noticed, asks, and shows the exact words it would work from: "You asked this on Wednesday, Thursday and today, at about 9 AM. Should I do it by myself every weekday at 9 AM?" Yes, Change it first (the routine form, filled in), No thanks. The word is **offer**.

An offer that's missed costs nothing, a wrong one costs trust. Every rule below is on that side.

1. **Plain code finds it, and no model.** At the end of a run that a person's message started, in their own chat with the bot, BotDesk looks at that message. Only when it could be such a request does it read what the person wrote there in the last 35 days, without anything longer than 400 characters. Runs of routines, events, teammates and groups ask nothing. A failure is logged and doesn't touch the run.
2. **The same request is the same words in the same order,** give or take a typo, "please", a greeting or an article. Another number, date, name, address or link makes it another request. So does another order: "Pay the invoices, don't remind the customers" isn't "Don't pay the invoices, remind the customers". A typo in a "not", a number or a name is no typo. It has 4 words to 400 characters, no file and no slash command.
3. **The words have to mean something without the chat.** The routine starts with nothing but them: "Looks good, send it" would send a draft nobody saw. Three locks, since none sees everything. By structure: no offer when the bot wrote something by itself (a routine, a follow-up, an event) between one of these messages and the one the person wrote before it. By what goes out: when the request asks to send, publish, pay or delete something, or one of these runs did something outside BotDesk, no offer if the bot wrote anything else since the person last said these words, by itself or because they asked (before the first time: in the day before). A routine drafts at five, they say good night, and in the morning "Send our newsletter" is about that draft. By words (`runtime/chat_words.py`: English, German, Spanish, French, Urdu in both scripts, a little Japanese and Chinese): none for a message that opens with an answer ("yes", "ok", "go on") or with up to three words and a comma ("Works for me, send …"), points at something ("it", "them", "this one", "the second one", "your draft", or "the report" with no word about which) or names one date. "Summarise my emails and send it to me" is refused too.
4. **A rhythm is three of the last four working days or days, or the same weekday three weeks running,** at most three hours apart by the clock where the person is. The routine gets the earliest of these times, rounded down to the half hour, so that it's done when they would have asked. Without a time zone there's no offer. Asked again within half an hour counts as one time.
5. **It has to have gone well.** Every one of these runs ended, none stopped at a limit, and nobody undid what one did or denied what one asked for, also not a teammate's or a first try's. At least two of the messages began something new, instead of being one more line in a conversation, and before one of them nobody wrote for eight hours. That time the words did it alone: "Send our newsletter" an hour after "Write a newsletter about the sale", each time, is about that draft.
6. **A routine has to be able to start.** The code that picks a routine's model is asked first. A plan of the person's own that nobody chose answers only what they write themselves ([ADR 0046](0046-the-default-model.md)): with nothing else, there's no offer.
7. **The routine works from the person's last message, letter for letter.** Nothing a bot, an email or a page wrote gets into it, and nobody rewrites it.
8. **It's rare.** One offer a week, and one that waits for an answer, per person and bot. The same request is never offered twice, whatever the answer was. No offer when a routine of theirs with this bot does it, switched on or off, or a follow-up waits for it. After two times no in a row, none for 30 days, from any bot of the organization.
9. **A yes makes the routine the way the form does,** as that person and with every check, and pressed twice it makes one. If a routine of theirs with this bot speaks of the same thing, the card says so and makes nothing. In quite other words plain code can't see that, so the card names the routines they have with this bot, with their times. A no can be taken back on the card. Only the person who asked sees the offer.
10. **The card says what's true for this bot and this person now,** as the API works it out each time: what it does without asking (by its level, the organization's highest level, and what was saved with "Always allow" or earned, on Autonomous too for their computer) or that it asks, and that it can only start while their computer is on, when there's no other model. A teammate it gives a part of the work to is never looser than the bot, but has its own "Always allow". So the card names the teammates that did a part of it those times and what they do without asking. When another one it could ask does something without asking too, nobody knows which it asks tomorrow: then the card says "A teammate it asks follows its own rules and may not ask you first", and not that you're asked before anything is sent.

## Why not

- **An AI that guesses habits.** It would cost something after every run of everybody, and offer things nobody asked for. Counting what a person wrote can be explained in one sentence, and the card is that sentence.
- **Make the routine without asking.** A bot that starts by itself spends money and may send things. That is a person's decision.
- **A page of suggestions.** Nobody opens it. The moment to ask is right after the third time.
- **Once a month.** Three times are a quarter of a year of messages, and "the last Friday" and "the 30th" look the same until then.
- **Let the bot put it better.** Then the person approves a sentence they didn't write, for something that worked with theirs.

## Consequences

- It misses more than it finds: "my mails, please" and "anything new in the inbox?" are two requests here, and nobody gets an offer in a chat where a routine writes each morning before they do, or for what they only ask in the middle of a busy day. What sends or changes something is offered only where the chat is used for little else: any other answer of the bot since the last time is enough for none. That's the side to be wrong on.
- The lists of words know six languages. In others only the structure guards, and the exact words are on the card.
- Two names in small letters that are a typo apart ("marina", "martina") count as one, and working days are Monday to Friday everywhere. The words and the days are on the card.
- One small query after each answer in a person's own chat with a bot, one more when the message could be such a request, and a few small ones when there's a rhythm. Comparing 300 messages takes less than 50 ms, which a test holds: it runs where all runs wait.
- A chat that began in Slack ([ADR 0063](0063-talk-to-bots-from-slack.md)) gets no offers: there's no card to answer there. The routine a yes makes answers in the person's own chat with the bot.
- With a worker that sleeps ([ADR 0061](0061-a-server-that-sleeps.md)), the yes wakes it like any new routine, and it sets its alarm anew.
- Migration `a3f6d8b20c71`: the table `offers`. A row goes with its person, bot or organization, and when the person leaves.
