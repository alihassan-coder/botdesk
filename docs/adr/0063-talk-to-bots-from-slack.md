# ADR 0063: Talk to your bots from Slack

Status: accepted, 2026-12-26. The design with its sources is in [talking-to-bots-from-slack.md](../research/talking-to-bots-from-slack.md); this page holds what was decided and what was built differently. Adds to [ADR 0048](0048-notifications-on-your-phone.md) (approving outside BotDesk), [ADR 0013](0013-job-queue.md) (jobs) and [ADR 0054](0054-bots-that-come-back-and-carry-on.md) (follow-ups).

## Context

A team already has a place where it writes to each other. Going to another page to ask a bot something, and coming back to look whether it answered, is work. A member should write to a bot where they are, get the finished file there, and say yes to a small thing there.

It opens a second way into BotDesk. Whoever can write there can put bots to work with a member's own mail and files, so who is writing has to be certain, and a yes has to mean what was on the screen.

## Decision

**Each organization makes its own Slack app** from a manifest BotDesk fills in, and gives BotDesk its two keys. No server setting, no shared app, nobody in between. It asks for five permissions and sees nothing but its own private conversations.

**Two ways in, one door.** A server that is always on opens a line to Slack and holds it (Socket Mode): it works on a developer's PC and behind a firewall. A server that sleeps can't hold a line, so there a small route of the web app takes Slack's calls into a queue, which wakes the server. Both make the same `Envelope`, and `Door.receive` takes it without knowing which way it came (`src/channels/base.py`).

**Saved first, confirmed after.** Slack hears "got it" only once the message is in our database. It repeats what isn't confirmed, and a repeat does nothing: each Slack message is one row (`channel_updates`). After every new line, and every ten minutes for conversations used that day, BotDesk reads back what it may have missed.

**Who is this?** A member connects once: BotDesk shows a code (ten minutes, one use, only its hash kept), they send it to the app, and the app asks in Slack whose account this will be. From then on it goes by Slack's user id together with the workspace's, never by a name or an email address. Membership is checked for each message and each press. For everyone else nothing is saved, fetched or answered, beyond one sentence a day. Text that another app posted in a member's name was typed by nobody and is ignored.

**A Slack thread is a chat of its own, and a DM.** A new message starts one with the bot whose name it begins with (`Max, …`), else with the bot the member chose. It's a DM between that member and that bot like the one in BotDesk, so the bot may use the member's own connections and memory there and nowhere else. A member has one DM with a bot that opens from the bot itself; these stand beside it with a title of their own (`threads.began_in`).

**What goes out is worked out from what is saved.** `run_events` is already the list of everything that happens in a chat. Each linked chat remembers how far it is (`sent_up_to`), and a job brings Slack up to date. Follow-ups reach Slack that way without knowing about it.

**Exactly once, by looking.** Slack has no key against doubles, but it can be read. Each message carries an unseen random mark and is a row before it's sent. When nobody knows whether it arrived, BotDesk looks for the mark before it sends again.

**Approving there** is allowed when three things hold: the whole action is on the screen, we know who pressed, and it isn't one of the kinds that can't be taken back. So *Approve* stands on a card only when all of this is true:

- the risk is `write-internal`, `write-external` or `external-send`;
- everything it does fits in 2,500 characters, with nothing shortened and no attachments;
- it isn't one of the Manager's own actions, or an agent's on somebody's computer;
- the second opinion (ADR 0041) didn't object;
- the member hasn't switched it off for themselves, nor an owner for the organization. Both start on.

Otherwise the card says what is asked, with *Open in BotDesk* and *Deny*. The button carries a hash of the card's text. On a press the card is built again from the database; if it reads differently now, it's shown again and nothing is decided. The decision itself is the web's own function (`approval_controller.decide`).

**Never sent:** link previews (Slack would fetch an address a tricked bot wrote), `<!channel>` and other words that call people, a bot's bare name (it reads "Ada (BotDesk)"), and Slack's ready-made mark for approvals, which shows its buttons in a list next to nothing but a title.

**A routine set up from Slack reports in Slack.** The bot that makes it (the Manager) gives it a chat of its own (`routines.thread_id`), and that bot's first words begin a new thread there. Set up in BotDesk, it stays in BotDesk.

**One timed job,** `catch_up_channels`: chats that are behind, tries that are due, old rows. What is due and when it's next needed stand side by side in `channels/outbox.py` (`due`, `next_due`), for a server that sleeps in between.

## Different from the design

- Chats are DMs (`threads.began_in`), not a new kind and not groups: a member's own connections work only in their DM.
- No `heard_up_to` for each chat. One `last_heard_at` for the app is enough: reading back starts 15 minutes before it, and repeats do nothing.
- Slack's answers don't say which app a bot key belongs to, so "both keys belong to the same app" can't be checked while saving. It's checked with the first delivery, before anything in it is used.
- Cards and the working line appear under the app's own name, not the bot's. Slack may refuse to change or delete a message sent under another name.
- When somebody removes the app in Slack, Settings says so. Admins get no email about it.
- What comes in, what goes out and the cards live in `src/channels/`, not in `services/`: nothing else uses them.

## The mailbox: what is there, and what isn't

A server that sleeps ([ADR 0061](0061-a-server-that-sleeps.md)) can't use Slack yet. Built and tested with a pretend queue:

- **The web app's half** (`apps/web/src/lib/slack-mailbox.ts`): is the address one of ours (the organization's id and a keyed hash made with `SECRET_KEY`), at most 1 MB, Slack's question when the address is set up, and the call put into the queue byte for byte with the time it arrived.
- **The server's half** (`channels/mailbox.py`, `channels/slack/mailbox.py`): Slack's signature checked against those bytes and that time, then the same door. A letter that isn't Slack's is dropped; one that couldn't be saved is brought again.
- The manifest can name such an address instead of asking for Socket Mode, and the saved keys have room for the signing secret.

A press needs no `response_url`: the card is changed by the same call as over a line.

Left, once the queue of ADR 0061 is in `main`: two thin routes in the web app (one that Slack calls, one that the queue calls), a way to hand a letter to the API that proves where it comes from, and on such a server a field for the signing secret instead of the app key. **Unproven:** whether a real Slack gets its answer within 3 seconds there, whether its queue keeps the bytes as they are, and how long the first answer takes while the server wakes.

## Why not

- **One BotDesk app in Slack's directory for everybody.** Slack would have to review it, a server of your own couldn't use it, and one key would open every organization.
- **Recognising people by their email address.** It needs one more permission, an address there can belong to a guest or change, and one wrong match hands over somebody's bots.
- **Slack's Python library.** It repeats some calls by itself when a connection breaks, and then nobody knows whether something was sent twice.
- **Channels.** Everybody there reads the answer. They come later, with a review of their own.

## Consequences

- Whoever takes over a member's Slack account can use that member's bots and approve small things. The limits above, the switch, *Disconnect* and the audit log are what stands against it.
- Whoever made the app can see its keys in Slack and read its conversations.
- Everything in these chats is also kept by Slack, under the company's rules. The connect screen says so before the button.
- **Only tested against a pretend Slack** (`tests/support/slack_fake.py`). What only the real one can show is a checklist in [docs/testing/slack.md](../testing/slack.md).
