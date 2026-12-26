# ADR 0063: Talk to your bots from Slack

Status: accepted, 2026-12-26. The design with its sources is in [talking-to-bots-from-slack.md](../research/talking-to-bots-from-slack.md); this page holds what was decided and what was built differently. Adds to [ADR 0048](0048-notifications-on-your-phone.md) (approving outside BotDesk), [ADR 0013](0013-job-queue.md) (jobs) and [ADR 0054](0054-bots-that-come-back-and-carry-on.md) (follow-ups).

## Context

A team already has a place where it writes to each other. Going to another page to ask a bot something, and coming back to look whether it answered, is work. A member should write to a bot where they are, get the finished file there, and say yes to a small thing there.

It opens a second way into BotDesk. Whoever can write there can put bots to work with a member's own mail and files, so who is writing has to be certain, and a yes has to mean what was on the screen.

## Decision

**Each organization makes its own Slack app** from a manifest BotDesk fills in, and gives BotDesk its two keys. No server setting, no shared app, nobody in between. It asks for five permissions and sees nothing but its own private conversations.

**Two ways in, one door.** A server that is always on opens a line to Slack and holds it (Socket Mode): it works on a developer's PC and behind a firewall. A server that sleeps can't hold a line, so there a small route of the web app takes Slack's calls into a queue, which wakes the server. Both make the same `Envelope`, and `Door.receive` takes it without knowing which way it came (`src/channels/base.py`).

**Saved first, confirmed after.** Slack hears "got it" only once the message is in our database. It repeats what isn't confirmed, and a repeat does nothing: each Slack message is one row (`channel_updates`). After every new line, and every ten minutes for conversations used that day, BotDesk reads back what it may have missed. **Nothing it couldn't read is dropped:** new messages are read before old threads, and when Slack says "not so fast" (about 50 looks a minute) BotDesk waits as long as it's told and goes on at the same place. What's still unread stays on the list for the next round, and "heard up to" doesn't move until the list is empty, so a restart begins there again.

**In the order it was written.** A reply that comes down the line for a thread still on that list waits: the thread is read next, and then the reply is passed on. Else the bot would answer it without what was written before it. The line itself waits at most two seconds for that. Then the reply stays unconfirmed, Slack brings it again, and by then it's a repeat. When the thread can't be read, the reply is answered all the same.

**Who is this?** A member connects once: BotDesk shows a code (ten minutes, one use, only its hash kept), they send it to the app, and the app asks in Slack whose account this will be. From then on it goes by Slack's user id together with the workspace's, never by a name or an email address. Membership is checked for each message and each press. For everyone else nothing is saved, fetched or answered, beyond one sentence a day. Text that another app posted in a member's name was typed by nobody and is ignored.

**A Slack thread is a chat of its own, and a DM.** A new message starts one with the bot whose name it begins with (`Max, …`), else with the bot the member chose. It's a DM between that member and that bot like the one in BotDesk, so the bot may use the member's own connections and memory there and nowhere else. A member has one DM with a bot that opens from the bot itself; these stand beside it with a title of their own (`threads.began_in`).

**What goes out is worked out from what is saved.** `run_events` is already the list of everything that happens in a chat. Each linked chat remembers how far it is (`sent_up_to`), and a job brings Slack up to date. Follow-ups reach Slack that way without knowing about it.

**Exactly once, by looking.** Slack has no key against doubles, but it can be read. Each message carries an unseen random mark and is a row before it's sent. When nobody knows whether it arrived, BotDesk looks for the mark before it sends again.

**Never gone without a word.** Slack refuses a whole message when one thing in it is too much, and its limits are on its own pages, not in its answers. So a table with more than 100 rows, 20 columns or 10,000 characters is named in the message and goes along whole in `answer.md`, like the rest of a very long answer. An answer that's refused all the same comes once more as plain words in pieces of at most 3,500 characters, and refused again one sentence says "The answer is in BotDesk", with the address written out. The same for a file, and for a card that asks for a yes. That last sentence has no button: the button may be what Slack refused (nobody has seen yet what it says to one that leads to `http://localhost:3000`), and an approval nobody hears of just runs out.

**Two servers with the same keys.** Slack gives each message to one of them, so what one didn't get, the other one answers. While that's so, nothing written since then is passed on from reading back, or both would answer it; what comes down the own line is answered as always. Slack says how many lines are open only when one opens, so it can take hours until a server notices: for that long both may answer, and Settings says so. Once the other one is gone, reading back begins again with what's written from then on. After a gap of our own nobody knows when the other one went: then everything since we last heard something is read, because an answer too many is better than a message nobody read.

**Approving there is a list of what may, not of what may not.** A person in Slack sees the card and nothing around it. *Approve* stands on it only when all of this is true:

- the tool belongs to a plugin that BotDesk ships, and says itself that it may be approved in a messaging app (`ToolSpec.approve_in_chat`, off by default). Today these are Gmail's `send` and `create_draft`, and the demo plugin's email and note. Not Gmail's `send_draft`: BotDesk didn't write that draft, so it's decided where a person can open it next to the card. A calendar plugin's "make an event" would belong here too; there is none yet. A test walks through every shipped tool, so a new one is a decision, and it fails when one that spends, deletes or handles credentials says so. The SDK refuses such a plugin too;
- so never a tool of an MCP server or an organization's own API, whatever that calls itself or its risk; never a click in the browser, whose page isn't on the card; never what works on a computer, in a file or in BotDesk itself;
- the risk of this call is `write-internal`, `write-external` or `external-send`;
- everything the tool will be called with stands on the card, and nothing else: at most 20 fields and 2,500 characters, nothing shortened, nothing filled in unseen, no attachments;
- the second opinion (ADR 0041) didn't object;
- the member hasn't switched it off for themselves, nor an owner for the organization. Both start on.

Each field's name stands apart from its value, the value in a block of its own. In one text, a message that says "Hi", and under it "To: omar@acme.dev", would read like the next field.

*(Corrected on 2026-12-26 after a review. The first version listed what may not be approved there: the kinds of risk, attachments, the Manager's and local agents' tools. An MCP tool named `delete_customer`, a refund, "click Place order" and an upload got the button.)*

Otherwise the card says what is asked, with *Open in BotDesk* and *Deny*. The button carries a hash of the card's text. On a press the card is built again from the database; if it reads differently now, it's shown again and nothing is decided. The decision itself is the web's own function (`approval_controller.decide`).

**Never sent:** link previews (Slack would fetch an address a tricked bot wrote), `<!channel>` and other words that call people, a bot's bare name (it reads "Ada (BotDesk)"), and Slack's ready-made mark for approvals, which shows its buttons in a list next to nothing but a title.

**A routine set up from Slack reports in Slack.** The bot that makes it (the Manager) gives it a chat of its own (`routines.thread_id`), and that bot's first words begin a new thread there. Set up in BotDesk, it stays in BotDesk.

**One timed job,** `catch_up_channels`, every ten minutes: chats that are behind, tries that are due, old rows. What is due and when it's next needed stand side by side in `channels/outbox.py` (`due`, `next_due`). The same look happens when a process starts, and after the connection that brings it news was gone.

**Without Slack it costs nothing.** While no organization uses it, one query every ten minutes asks whether that's still so, and nothing else runs: no look at chats, and the outbox doesn't listen to the event bus, so no connection is kept open for it. Saving an app tells the listener at once. Where the worker sleeps ([ADR 0061](0061-a-server-that-sleeps.md)) nothing of Slack starts at all: a line that's open, or an outbox that listens, would keep it awake for good. Settings says in one sentence that Slack needs a server that's always on, also for an app that was set up before; it can still be removed.

## Different from the design

- Chats are DMs (`threads.began_in`), not a new kind and not groups: a member's own connections work only in their DM.
- No `heard_up_to` for each chat. One `last_heard_at` for the app is enough: reading back starts 15 minutes before it, and repeats do nothing.
- Slack's answers don't say which app a bot key belongs to, so "both keys belong to the same app" can't be checked while saving. It shows when somebody writes: a delivery names another app (`api_app_id`), or the key that answers doesn't know the conversation. Settings then says that the keys look mixed up. Nothing is switched off for it: a wrong guess must not end Slack for everybody.
- An app is recognised by Slack's id for it, which stands in the app key. Its bot's id can change when it's installed again, and nobody should have to connect again for that.
- Cards and the working line appear under the app's own name, not the bot's. Slack may refuse to change or delete a message sent under another name.
- When somebody removes the app in Slack, Settings says so. Admins get no email about it.
- What comes in, what goes out and the cards live in `src/channels/`, not in `services/`: nothing else uses them.

## The mailbox: what is there, and what isn't

A server that sleeps ([ADR 0061](0061-a-server-that-sleeps.md)) can't use Slack yet (`WORKER_SLEEPS`: `channel_service.unavailable`). Built and tested with a pretend queue:

- **The web app's half** (`apps/web/src/lib/slack-mailbox.ts`): is the address one of ours (the organization's id and a keyed hash made with `SECRET_KEY`), at most 1 MB, Slack's question when the address is set up, and the call put into the queue byte for byte with the time it arrived.
- **The server's half** (`channels/mailbox.py`, `channels/slack/mailbox.py`): Slack's signature checked against those bytes and that time, then the same door. A letter that isn't Slack's is dropped; one that couldn't be saved is brought again.
- The manifest can name such an address instead of asking for Socket Mode, and the saved keys have room for the signing secret.

A press needs no `response_url`: the card is changed by the same call as over a line.

Until the mailbox works, a server that sleeps isn't woken for Slack: `catch_up` does nothing there, so `catch_up_channels` names no next time (`_next_in_slack` in `jobs/tasks.py`). A chat that was due when it was switched over would otherwise wake it again and again.

Left: two thin routes in the web app (one that Slack calls, one that the queue calls), a way to hand a letter to the API that proves where it comes from, and on such a server a field for the signing secret instead of the app key. **Unproven:** whether a real Slack gets its answer within 3 seconds there, whether its queue keeps the bytes as they are, and how long the first answer takes while the server wakes.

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
