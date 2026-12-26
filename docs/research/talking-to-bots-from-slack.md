# Talk to your bots from Slack (and later Telegram): research and design

2026-12-26. Written against `main` at `ac463540`. Nothing in the repository was changed, nothing was run. This replaces `design-telegram.md`: same module, but Slack is built first.

**How the sources were read.** Slack's own documentation, today, from this computer. Slack answers here (`slack.com`, `wss-primary.slack.com`, `files.slack.com`, `api.slack.com`); `api.telegram.org` timed out again today. What I could not confirm is in [section 16](#16-not-confirmed) and marked **(not confirmed)** where it matters.

---

## 1. The recommendation

1. **Each organization makes its own Slack app, from a link BotDesk prepares.** Not one shared app for the whole server. It is a few minutes of clicking, once per organization, and it avoids Slack's limits and rules for apps that travel between companies ([section 2](#2-which-slack-app)).
2. **BotDesk's worker keeps a line open to Slack (Socket Mode).** Nothing has to call our server, so there is no public address, nothing to wake up, and the same code works on the live server, on a self-hosted one and on this PC ([section 3](#3-how-slack-reaches-botdesk)).
3. **First release: the private conversation with the app.** Each message starts a chat with one bot, in its own thread. Bots show their own names. Files both ways. Small actions are approved with a button. Then channels (`@BotDesk`), then one Slack app per bot.
4. **Someone is recognised only after connecting their account** with a one-time code from BotDesk. Never by email, name or picture.
5. **Telegram is second,** on the same module ([section 14](#14-telegram-second)). WhatsApp should not be built.

**What this changes for the owner:** we can try it from this PC, without the live server, which is still down. Nothing has to be set in Vercel.

---

## 2. Which Slack app

| | A. One app for the BotDesk server, installed with OAuth | **B. An app per organization, from a manifest** | C. A Slack app per BotDesk bot |
|---|---|---|---|
| Setting up | one click per organization, after the server's owner has set up the app | a few minutes per organization, two keys to copy | after B, a few clicks per bot |
| What Slack calls it | "unlisted" everywhere except its home workspace | "internal" | "internal" |
| Reading a conversation's history | **1 request a minute, 15 messages** | 50 or more a minute, up to 999 messages | same as B |
| May a company refuse it? | some allow only admins, or only Marketplace apps | only the usual approval by their own admin | same as B |
| Who answers to Slack for it | whoever runs the BotDesk server: privacy policy, support contact, deleting data, reporting leaks | the organization, for its own data | same as B |
| If a key leaks | every organization's Slack | one organization | one bot |
| `@Ada` works in Slack | no, only `@BotDesk` | no, only `@BotDesk` | yes |

Sources: [app types and distribution](https://docs.slack.dev/app-management/distribution), [history limits](https://docs.slack.dev/reference/methods/conversations.history), [rate limits](https://docs.slack.dev/apis/web-api/rate-limits).

**Decision: B now, C later, A only if someone runs BotDesk for many companies.** The tables fit all three.

Why B and not the one-click A:

- **We need the history.** Reading back a conversation is how we find messages that were missed, and how we find out whether an unsure message arrived ([sections 3](#3-how-slack-reaches-botdesk) and [10](#10-one-message-out)). An unlisted app may ask once a minute. That is not enough for more than a couple of people.
- **Unlisted is meant for trying out.** Slack describes it as a way to run a pilot, and wants apps for wide commercial use in the Marketplace. The Marketplace isn't open to us now: it asks for at least 10 active installs during review, and since November 2026 it doesn't review apps with little use ([September](https://docs.slack.dev/changelog/2026/09/01/slack-marketplace-install-requirement), [November](https://docs.slack.dev/changelog/2026/11/02/slack-marketplace-submission-criteria)). It also refuses Socket Mode.
- **It is what similar products do.** [OpenClaw](https://docs.slack.dev/ai/openclaw-slack-plugin) (described on Slack's own site) and [Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/slack) both give people a ready manifest and Socket Mode.

### Slack's rules, and what they mean for us

This is my reading, not legal advice.

| Rule | For us |
|---|---|
| Apps and templates given to customers of a paid product need an agreement with Slack ([API terms](https://slack.com/terms-of-service/api)) | BotDesk is free, so this seems not to apply. It would the day somebody sells BotDesk as a service |
| **Slack messages may never be used to train an AI** ([developer policy](https://docs.slack.dev/developer-policy)) | BotDesk trains nothing, but **some free AI plans do**: Google says it uses what is sent through the unpaid Gemini API to improve its products ([terms](https://ai.google.dev/gemini-api/terms)). An organization on such a plan would break Slack's rule by using this feature. The setup page says so |
| Ask only for permissions that are used (same policy) | Five, listed in [section 4](#4-permissions-and-the-manifest) |
| Apps used outside your own organization need a privacy policy and a support contact, and must delete data within 14 business days after removal | Falls on the server's operator with A. With B the organization is its own developer |
| AI in the Marketplace: warn about wrong answers, name the model, no weighty decisions without a person ([guidelines](https://docs.slack.dev/slack-marketplace/slack-marketplace-app-guidelines-and-requirements#ai-components)) | Not binding for B. We follow them anyway: approvals already do the last one |

I found no rule that forbids an AI assistant in Slack; Slack has guides for building them. Its special look for AI apps (a "working" state with a Stop button, a list of sessions) **needs a paid Slack plan and is closed to guests** ([guide](https://docs.slack.dev/ai/developing-agents)). So the first release uses ordinary messages, which work on Slack's free plan too.

**The free plan's own limits:** 10 apps in a workspace, and messages older than 90 days are hidden ([help page](https://slack.com/help/articles/115002422943-Usage-limits-for-free-workspaces)). Ten apps is one more reason not to start with one app per bot.

### Later: C, an app per bot

Since 11 December 2026 one app may create and install others ([Add to Slack](https://docs.slack.dev/app-management/add-to-slack)). A product that serves many companies must ask Slack to join a pilot, but **an organization's own app may do it in its own workspace without asking.** That is a point for B: the app made today can later create "Ada" and "Max", each with its own picture and a real `@Ada`. It needs a much stronger key (one that can change apps), so it gets its own design.

---

## 3. How Slack reaches BotDesk

Slack offers two ways ([comparison](https://docs.slack.dev/apis/events-api/comparing-http-socket-mode)): it calls a web address of ours, or we open a connection and it sends everything through that (**Socket Mode**).

| Situation | Socket Mode, held by the worker | Slack calls our address |
|---|---|---|
| Everything awake | saved, then confirmed | same |
| **After a quiet time** (the API's first answer took 9 seconds on 23 December) | no difference, the worker doesn't sleep | must answer in **3 seconds**: the first try fails, the second comes almost at once and probably fails too, then after 1 minute, then after 5, then no more ([retries](https://docs.slack.dev/apis/events-api#retries)) |
| **A button after a quiet time** | works | the person sees an error ([docs](https://docs.slack.dev/interactivity/handling-user-interaction#acknowledgment_response)). No repeat is described, so they press again |
| Server away for an hour | the messages aren't sent to us. We read them back when we return | same, or hourly repeats for 24 hours if the app's owner turns on *Delayed Events* by hand ([docs](https://docs.slack.dev/apis/events-api#delayed-events-retry)) |
| Self-hosted without a public address, or this PC | works | impossible |
| Is it really Slack? | we called Slack, over an encrypted line, with our key | every call must be checked against its signature |
| Many organizations | one connection each, so there is an end to it | fits better |
| What Slack recommends | for behind a firewall and for development | for production |

**Decision: Socket Mode first, on every kind of server.** Slack recommends the other for production, so here is why I still choose it:

- **The worker has to be running anyway.** Without it no bot answers. Listening there adds nothing new that can be down. On Vercel it is a daemon, which runs all the time and may call out ([docs](https://vercel.com/docs/daemons)).
- **It takes away the wake-up problem** instead of working around it.
- **The way we test is the way it runs.** We can use a real Slack from this PC.
- **No new door in our server.** No signature to get wrong, no public address to flood.

The second way stays possible, since both deliver the same contents. Build it when one server has more than some hundred organizations, or runs on a host without an always-running process.

### Rules for the listener

Hermes has open reports of exactly the ways this can fail, some from Slack's own disturbance on 22 October 2026: [connections that looked healthy but delivered nothing for hours](https://github.com/NousResearch/hermes-agent/pull/143350), and [messages lost while disconnected](https://github.com/NousResearch/hermes-agent/issues/153137). So:

1. **Save first, then confirm.** Slack repeats what isn't confirmed.
2. A connection counts only after Slack's `hello`. None within 30 seconds: start again.
3. When Slack announces a restart (it does every few hours), or after 30 silent minutes, open a second connection first and close the old one after its `hello`. Slack [allows ten](https://docs.slack.dev/apis/events-api/using-socket-mode#connections).
4. **Read back.** After every connect, and every 10 minutes for conversations used in the last day, ask Slack for messages newer than the last one we have. This repairs every kind of gap. Messages older than 12 hours aren't answered; the person gets one line saying so.
5. `hello` also tells how many connections the app has. More than ours means that a second server, or a stranger, holds the same keys and takes away part of the messages. The settings page then warns.
6. While nobody writes, the listener doesn't touch the database.

---

## 4. Permissions and the manifest

| Permission | Why | When |
|---|---|---|
| `im:history` | get and re-read messages in the app's private conversations. It covers nothing else in Slack | first release |
| `chat:write` | answer | first release |
| `chat:write.customize` | show "Ada" instead of "BotDesk" | first release |
| `files:write`, `files:read` | send and receive files | first release |
| `app_mentions:read` | hear `@BotDesk` in a channel | second release |
| `connections:write` | open the connection. Belongs to the second key, which can do nothing else | first release |

**Left out on purpose:** the member list and email addresses (`users:read`, `users:read.email`), and reading channels (`channels:history`, `groups:history`). [Hermes asks for thirteen](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/slack). A new permission later means changing the manifest and installing again; BotDesk shows the steps.

The manifest BotDesk puts into the link `https://api.slack.com/apps?new_app=1&manifest_json=…` ([sharing manifests](https://docs.slack.dev/app-manifests#sharing)). Not yet checked by Slack:

```json
{
  "display_information": { "name": "BotDesk", "description": "Your BotDesk bots, in Slack." },
  "features": {
    "app_home": { "home_tab_enabled": false, "messages_tab_enabled": true, "messages_tab_read_only_enabled": false },
    "bot_user": { "display_name": "BotDesk", "always_online": false }
  },
  "oauth_config": { "scopes": { "bot": ["im:history", "chat:write", "chat:write.customize", "files:read", "files:write"] } },
  "settings": {
    "event_subscriptions": { "bot_events": ["message.im", "app_uninstalled", "tokens_revoked"] },
    "interactivity": { "is_enabled": true },
    "socket_mode_enabled": true,
    "org_deploy_enabled": false,
    "token_rotation_enabled": false
  }
}
```

**A shorter way exists, for later.** With one very strong key (it can change all of that person's Slack apps for 12 hours) BotDesk could create the app itself and get the second key back ([`apps.manifest.create`](https://docs.slack.dev/reference/methods/apps.manifest.create)). Copying two weak keys is the better first step.

---

## 5. Several bots in one app

**Showing them.** With `chat:write.customize` each message carries its own name and picture ([docs](https://docs.slack.dev/reference/methods/chat.postMessage#authorship)). The name is written "Ada (BotDesk)", so that a bot called "Omar Khan" is never taken for a person. Pictures must be image files at a public address. Ours are drawn by the web app, so they need to be exported as PNG once. A server without a public address shows names only.

**Addressing them.** Such a name is only a label. There is no Slack user behind it, so `@Ada` can't exist. Instead:

| Where | Which bot answers |
|---|---|
| A new message in the app | the one chosen in Settings under "Who answers first?" (the Manager at the start) |
| It begins with a bot's name: "Max, …", "Max: …" or "@Max …" | Max |
| A reply inside a thread | the bot of that thread; `@Max` inside it brings Max in, like in BotDesk |
| The word `bots` alone | a list with a button per bot, which starts a thread with that bot |
| Later, in a channel: "@BotDesk Max, …" | Max; without a name, the one chosen for that channel |

**One Slack thread is one BotDesk chat.** A new message starts a chat, the bot answers in its thread, and whoever writes on there stays in it. Nobody has to know which bot is "on" at the moment, and several can work at once. BotDesk itself talks in threads, and Slack's own agent sessions [work the same way](https://docs.slack.dev/ai/agent-sessions), so we can move to those later.

The price: someone who writes the next question *below* the thread starts from zero. The first answer therefore ends with "Reply in this thread to go on. A new message starts a new chat." An answer that comes back later by itself (a follow-up, a routine) is also shown in the main conversation (`reply_broadcast`), so it doesn't hide in an old thread.

**Commands are plain words,** alone in a message: `help`, `bots`, `stop`, `approvals`, `disconnect`. Slack's slash commands [don't work inside threads](https://docs.slack.dev/interactivity/implementing-slash-commands).

---

## 6. What similar products teach

OpenClaw has published 723 security advisories; I read the list again today. 17 mention Slack, 12 of them in the title, and all 17 name a fixed version. Each became a rule here.

| What went wrong | Our rule |
|---|---|
| Buttons and dialogs skipped the check that messages had ([GHSA-x2ff](https://github.com/openclaw/openclaw/security/advisories/GHSA-x2ff-j5c2-ggpr)); so did reactions, group conversations and slash commands ([GHSA-rm2p](https://github.com/openclaw/openclaw/security/advisories/GHSA-rm2p-j3r7-4x4j), [GHSA-58qx](https://github.com/openclaw/openclaw/security/advisories/GHSA-58qx-6m8p-wh2j), [GHSA-v773](https://github.com/openclaw/openclaw/security/advisories/GHSA-v773-r54f-q32w)) | **One door.** Everything goes through the same "who is this?" function. We subscribe only to what we handle |
| People were recognised by their display name, which anyone can change ([GHSA-c29c](https://github.com/openclaw/openclaw/security/advisories/GHSA-c29c-2q9c-pc86)) | Only Slack's user id together with the workspace id |
| Someone allowed to approve one kind of thing could approve another ([GHSA-wv26](https://github.com/openclaw/openclaw/security/advisories/GHSA-wv26-j37q-2g7p)) | A press calls the same function as the web, which checks rights for that very action |
| Other people's words in a thread reached the bot as context ([GHSA-qm77](https://github.com/openclaw/openclaw/security/advisories/GHSA-qm77-8qjp-4vcm)); a channel's description became part of its instructions ([GHSA-782p](https://github.com/openclaw/openclaw/security/advisories/GHSA-782p-5fr5-7fj8)) | Both are outside text. Names and descriptions of channels never enter instructions |
| A file could be fetched from another conversation ([GHSA-v7hh](https://github.com/openclaw/openclaw/security/advisories/GHSA-v7hh-7676-rg67)) | Only files that came with that person's own message |
| An old secret still worked after it was changed ([GHSA-275c](https://github.com/openclaw/openclaw/security/advisories/GHSA-275c-xpvc-jgfw)) | New keys close the old connection before the new one opens |

**Reliability.** People got [answers twice](https://github.com/openclaw/openclaw/pull/138221), because the program sent again when Slack's confirmation got lost, and [empty messages](https://github.com/openclaw/openclaw/issues/142897), because a repeat was treated as new. Slack's own Python library also [repeats once by itself](https://github.com/slackapi/python-slack-sdk/blob/main/slack_sdk/http_retry/builtin_async_handlers.py) when a connection breaks. That is why we write the few calls we need with `httpx` instead of using it: we must know what happened. `websockets` already comes with `uvicorn[standard]`, so no new package is needed.

---

## 7. The module

New package `apps/api/src/channels/`. The word **channel** means "a messaging app" in our code; people see "Slack".

```python
class Channel(Protocol):
    """One messaging app. Knows its API and nothing about threads, members or approvals."""
    kind: str                       # "slack", later "telegram"
    limits: Limits                  # longest text, biggest file each way, button data size, has threads

    async def send(self, to: Address, what: Text | Document | Card, mark: str) -> str:  # their message id
    async def find(self, to: Address, mark: str, since: datetime) -> str | None: ...     # did it arrive?
    async def edit(self, to: Address, their_id: str, what: Text | Card) -> None: ...
    async def busy(self, to: Address, line: str | None) -> None: ...                     # None: finished
    async def fetch(self, file: TheirFile, most: int) -> bytes: ...
    async def missed(self, to: Address, after: str) -> list[Incoming]: ...

class Listens(Protocol):                                                                 # Slack
    async def listen(self, handle: Callable[[Incoming], Awaitable[None]]) -> None:
        """Stays connected. Confirms each item to them only after `handle` has returned."""

class IsCalled(Protocol):                                                                # Telegram; Slack over HTTP later
    async def read(self, headers: Mapping[str, str], body: Callable[[], Awaitable[bytes]]) -> Incoming | None:
        """Checks that the app itself is calling. Raises NotFromThem."""
```

- `Incoming` is one of `Said`, `Pressed`, `Gone`. Each names the sender by fixed ids, or says there is none.
- `send` fails in five ways, and the outbox decides by them: `NotSent` (try again), `MaybeSent` (look with `find`), `Wait(seconds)`, `Gone` (removed, or the keys are revoked), `Refused` (this can't be shown).
- `find` and `missed` may answer "I can't", which Telegram always does.

Who may do what, which chat, sending in order and approval cards are BotDesk's, and the same for every app.

---

## 8. Who is who

### Tables

One additive migration after the current head (`3f8a6c1d7b42`). Nothing existing changes.

| Table | Holds | Never twice |
|---|---|---|
| `channel_apps` | an app our server speaks through: `kind`, `external_id` (workspace and app id), `org_id` (empty for a shared one, like Telegram's), `name`, `sealed_keys`, `state`, `last_error`, `last_heard_at` | `kind, external_id` |
| `channel_accounts` | which member a Slack person is: `channel_app_id`, `external_user_id`, `external_team_id`, `external_dm_id`, `user_id`, `shown_name`, `first_bot_id`, `may_approve`, `linked_at` | app and `external_user_id`; app and `user_id` |
| `channel_link_codes` | an open code: `user_id`, `channel_app_id`, `code_hash`, `expires_at`, `claimed_by` | one per member and app |
| `channel_chats` | a thread there ↔ a chat here: `external_chat_id`, `external_thread_id`, `thread_id`, `account_id`, `state`, `sent_up_to` (last `run_events` id handled), `heard_up_to` | conversation and thread; app and `thread_id` |
| `channel_updates` | what arrived: `external_chat_id`, `external_message_id`, `message_id`, `state`. No content | conversation and `external_message_id` |
| `channel_deliveries` | what we sent: chat, `subject` (message, file or approval), `subject_id`, `part`, `mark`, `content_hash`, `state`, `external_message_id`, `attempt` | chat, subject and part |

Repeats are recognised by **Slack's message id in that conversation**, not by the event's id. One message can arrive as two events, and what we read back has no event id at all.

### Connecting a person

1. *Settings → You → Slack → Connect.* BotDesk shows `connect` and a code, with *Copy*, and *Open Slack*, which opens the app's conversation ([deep link](https://docs.slack.dev/interactivity/deep-linking)). The code is made like the one for computers (ADR 0052): 80 bits, 10 minutes, one use, only its hash kept.
2. The person sends it to the app. The app asks: **"Connect this Slack account to Sara Khan (s…@acme.com) in BotDesk?"** with *Yes, that's me* and *No*.
3. *Yes*, pressed by the same Slack user, makes the link. BotDesk's page changes to "Connected as sara.khan in Acme".

**Why not by email.** Reading addresses needs an extra permission, an address in Slack can belong to a guest or change, and one match would hand over somebody's bots. I can't show that it is safe, so it isn't offered, not even as a suggestion.

**Why not the way Slack suggests.** [Slack's guide](https://docs.slack.dev/authentication/binding-accounts-across-services) starts in Slack: the app sends a link, and whoever opens it while signed in to the other product is connected. Then an attacker only has to get a colleague to open *their* link, and the attacker's Slack gets the colleague's bots. With our direction the worst case is that a victim types into the attacker's bots, and the question in step 2 shows the wrong name first.

**Later, one click:** *Sign in with Slack* started from BotDesk's page is as safe and needs no code. It needs a third key and an `https` address, and I couldn't confirm that it works for an app that isn't distributed.

### Everyone else

| Who | How we know | What happens |
|---|---|---|
| A colleague without a link | no account row | one sentence, at most once a day: "This is for people who use BotDesk at Acme", with *Open BotDesk*. **Nothing they wrote is saved, fetched or answered** |
| A Slack guest | same | same. If a guest is a BotDesk member and connects, they are that member |
| Someone from another company (Slack Connect) | the message carries the sender's own workspace (`user_team`), a press carries `user.team_id`; it differs from the app's ([event fields](https://docs.slack.dev/apis/events-api)) | can't connect, not even with a valid code. In a shared conversation the other company keeps copies too |
| Another app or bot | `bot_id` or `app_id` on the message | ignored, so that bots can't talk in circles |
| **Another app writing in a member's name** | the same marks | ignored. Slack lets apps post as a person who allowed it, and such text wasn't typed by that person |

Membership is checked on every message and every press, not only when connecting.

---

## 9. One message in

1. The listener receives it and finds the app by its connection.
2. **Who is this?** as above. Only after this step may anything be saved or fetched.
3. Edits, deletions, joins and other special kinds are dropped. Only plain messages and messages with files go on.
4. Slack's text is turned into ordinary text: `<https://…|label>` becomes the real address, and the label too if it says something else; `&amp;` becomes `&`. Quoted and forwarded messages arrive separately (`attachments`) and are **not** the person's words ([section 12](#12-whose-words-count)).
5. In **one transaction**: save Slack's message id (a repeat stops here), create the chat if the thread is new, save the message, create the runs and queue their jobs, all through the function the web uses (`thread_controller.post_message`). Commit.
6. **Now** confirm to Slack. If saving failed we don't confirm, and Slack repeats.

From here it is an ordinary message by that member: mentions, budgets and the queue work as they do today.

- **Files.** The message waits until its files are here. A job checks the size Slack gives, downloads with our key and saves through `file_service`; then step 5 follows. Slack allows 1 GB, we allow the server's own limit (4 MB per file on the live server, 25 MB self-hosted), and say so when a file is too big. **The key goes only to `https://files.slack.com`, compared exactly, without following redirects.** Slack [warns](https://docs.slack.dev/messaging/working-with-files#download) that other apps can put any address there; files kept elsewhere are refused.
- **Voice clips** are refused kindly in the first release. Only the API can transcribe today, not the worker.
- **Order.** Two messages sent in the same second can swap. Accepted.

---

## 10. One message out

**`run_events` is already the list of everything that happens in a chat, committed in order.** Each linked chat keeps one number, `sent_up_to`, and a job sends what comes after it. None of the many places that write events has to know about Slack, and a follow-up or a routine reaches Slack without extra work.

- **What starts it.** The event bus wakes a small "pump" (in the API and in the worker, since each hears different events first), which queues `send_to_channel` for that chat, one waiting at most. A job once a minute looks for chats that are behind, so a lost wake-up costs a minute, never a message.
- **Order.** The job holds a lock per Slack conversation: one message at a time, about one a second, which is [Slack's limit](https://docs.slack.dev/apis/web-api/rate-limits#posting-messages).

| In the chat | In Slack |
|---|---|
| a bot's message | the text under the bot's name, its files after it |
| the same message, changed | edited if the text differs |
| the member's message typed in BotDesk | one quiet line: "You wrote in BotDesk: …" |
| a bot at work, after 4 seconds | one line: "Ada is working: reading 3 files", with *Stop*. Updated at most every 5 seconds, taken away at the end |
| an approval, asked or decided | a card, later edited ([section 11](#11-approvals)) |
| failed, or needs a check | one sentence and *Open in BotDesk*, without the error's details |

**The answer is always a new message, never an edit of the working line.** As far as I know Slack notifies for new messages and not for edits; to be tried.

**Text.** Slack has a block that takes [ordinary Markdown](https://docs.slack.dev/reference/block-kit/blocks/markdown-block), tables and code included, up to 12,000 characters. So we need no converter. A longer answer is sent as its beginning plus the whole as a file. Three things are always done:

- **Link previews off** (`unfurl_links` and `unfurl_media`). Slack fetches links to preview them, so a tricked bot could send data out through a link nobody clicked. Slack's [security page](https://docs.slack.dev/concepts/security#control-outbound-connections-and-link-unfurling) gives the same advice.
- `<!channel>`, `<!here>` and `<@…>` in a bot's text are made harmless, so no bot can call a whole channel.
- The separate short text of a message is left empty. Slack then builds it from the message itself, for screen readers as well ([docs](https://docs.slack.dev/reference/methods/chat.postMessage#accessibility)).

**Word by word** comes later. Slack can do it ([`chat.startStream`](https://docs.slack.dev/reference/methods/chat.startStream)): at most 10 minutes and 12,000 characters per answer, and inside a thread. It fits short answers, not our long jobs.

### Exactly once

**Slack documents no key against doubles.** Two error names in the reference hint at one (`client_msg_id`), but it isn't among the arguments, so we don't rely on it. Slack has something Telegram lacks, though: **we can look.** Every message carries an invisible random mark ([metadata](https://docs.slack.dev/messaging/message-metadata)), and we may read our own conversations back.

Each part is saved as `sending` *before* the call, and as `sent` with Slack's message id after it.

| What happened | What we do | What the person sees |
|---|---|---|
| Never connected | again after 30 s, 2 min, 10 min, 1 h | once, later |
| 429 | wait as long as Slack says; the rest of that chat waits too | once, later |
| The job ran twice | the row says `sent` | once |
| **The connection broke while sending, the server died then, or Slack reported an internal error** (it says part may have worked) | wait 10 seconds, read that thread, look for the mark. Found: done. Not found: send again | **once** |
| The same, and the looking fails too | keep trying to look, up to an hour, then send again | almost always once |
| A file | Slack lets each upload be finished [only once](https://docs.slack.dev/reference/methods/files.completeUploadExternal) | once |
| App removed or keys revoked | stop, and say so in Settings | nothing; it is all in BotDesk |

The mark can be read by other apps in that workspace, so it is only a random number.

---

## 11. Approvals

ADR 0048 says a yes is given in BotDesk, not on the lock screen, because there you can't see what you agree to. Slack is different if, and only if, three things hold, and a new ADR (0061) should say so: **the whole action is on the screen, we know who pressed, and it isn't one of the actions that can't be taken back.**

**The card** shows, from the same data as the web's card (`approval_service.approval_out`): which bot, which action, whose account, every field in full with hidden characters made visible, why it asks, that the bot had read outside text, and the checker's warning. Contents are plain text, never formatted, so a link can't pretend to be another. Slack folds long text behind "See more"; the card turns that off ([`expand`](https://docs.slack.dev/reference/block-kit/blocks/section-block)).

**Approve is there only when all of these are true.** Otherwise the card says what is asked and has *Open in BotDesk* and *Deny*.

- The risk is `write-internal`, `write-external` or `external-send`. Never `spend`, `destructive` or `credential`.
- Everything fits in 2,500 characters, whole. Nothing is shortened. No attachments.
- It isn't one of the Manager's own actions (ADR 0029), a question from an agent on someone's computer (ADR 0033, 0042), or about giving a bot more trust.
- The checker didn't say that something looks wrong.
- The member left "approve from Slack" on.

**A yes counts for what was on the screen.** The button carries the delivery's id and a hash of the card's text. On a press:

1. The user id and the workspace id must be the account that card was sent to, in that person's private conversation. The button's data proves nothing by itself.
2. Build the card again from the database. Different from what they saw? Then it is updated, "This changed. Please look again", and nothing is decided.
3. Call the web's own function, `approval_controller.decide`. It checks who may decide and lets one decision through.
4. Take the buttons away and write "You approved this, 14:02" or "Approved in BotDesk by Omar". Decided or expired elsewhere: the same.

Writing "yes, do it" is not an approval. Changing the text, "always allow" and a note with a no stay in BotDesk.

**A trap to avoid.** Slack has a ready-made ["approval" mark](https://docs.slack.dev/messaging/message-metadata#approval-schema) for messages. It puts the buttons into the Activity list, next to a title only. Someone could then say yes without seeing what to. **We never send it,** and a test makes sure.

**In channels** (second release) anyone can press a button there, as Slack [points out](https://docs.slack.dev/ai/building-for-multiplayer#approvals). So the card always goes to the private conversation of whoever may decide, and the channel reads "Waiting for Sara's yes".

**If Slack calls us instead (later):** the signature covers the raw body, so the body is read first, at most 1 MB. Then the signature is compared in constant time, and anything older than five minutes is refused ([docs](https://docs.slack.dev/authentication/verifying-requests-from-slack)). The address contains our own id of the app, so we know which secret to check with.

---

## 12. Whose words count

| Who wrote it | What it is |
|---|---|
| a linked member, typed | their message, exactly as in the web |
| a linked member, **forwarding or sharing** someone's message | the part they typed is theirs; the shared part is **outside text**. The first release leaves it out and says so: "I can't read shared messages yet. Paste the part you mean" |
| a file they send | what a file is in BotDesk today |
| **anyone in a channel who isn't linked,** guests and other companies included | **outside text, always.** No orders, no runs, no decisions, not saved |
| channel names, topics, descriptions, Slack names | outside text; never part of instructions |
| other bots | nothing |

"Outside text" is saved the way webhook events are (a system message, a tainted run, ADR 0027), so an address in it never counts as given by a person (ADR 0037).

### Channels: the second release

- Linked members write `@BotDesk …`. The answer goes into a thread, and that thread is a chat of the member who asked. **Each new question there needs `@BotDesk` again,** because hearing the rest would mean reading everything everyone writes in the channel.
- An owner or admin has to let BotDesk into each channel, once, with a private button the app shows them.
- **Channels shared with another company: no answers.** Slack marks every event from such a channel (`is_ext_shared_channel`). The member gets a private line: "I don't answer where other companies read along."
- **The whole channel reads the answer,** also people without BotDesk. My proposal: in a channel a bot may use only what the whole organization may see. An answer built on someone's own mail, files or memory goes to them privately, and they decide whether to share it. This needs its own review before it is built.
- Reading a thread's earlier messages ("sum this up") needs two more permissions. Slack can offer them as [optional](https://docs.slack.dev/changelog/2026/03/16/optional-scopes). What is read is outside text.

---

## 13. Secrets, abuse, privacy, leaving

**The keys.** Two per organization: the bot key (answers, reads the app's private conversations) and the app key (only opens the connection). Both are entered in BotDesk by an owner or admin, sealed with `core/secrets.py` (own purpose, `botdesk:channels:v1`), never shown again, and never in a log, an error or a trace. **No server setting is needed.** BotDesk checks them before saving: both work, both belong to the same app, the permissions are right.

With the bot key a thief can read those conversations and write as the app, but **can't press buttons or write as a person.** With the app key they can listen in and take messages away; rule 5 of the listener notices that.

**One app, one server.** Two servers with the same keys each get only part of the messages. A trial therefore uses its own app, "BotDesk Test".

**Limits.** 20 messages a minute per member; strangers' messages are counted and dropped. Work is paid by the organization's own AI key or plan and stays inside its budgets. `channel_updates` are deleted after 30 days (reading back needs them longer than a webhook would), deliveries after 90.

**What leaves BotDesk.** Everything in a chat that runs through Slack: questions, answers, files, and the full text of what bots ask permission for. The connect screen says it before the button:

> Messages, files and approvals in this conversation are also kept by Slack, under your company's rules. People who manage your Slack may be able to read them. Your phone may show the start of a message on its lock screen. Chats you don't start in Slack stay in BotDesk.

**Ending it.**

- *Disconnect* in Settings, or the word `disconnect`: the link, codes and open buttons go. What is in Slack stays there.
- An admin removes Slack for the organization: BotDesk makes the bot key worthless, which [switches the bot off but doesn't remove the app](https://docs.slack.dev/reference/methods/auth.revoke), and deletes all its rows about Slack. The app and its second key have to be deleted in Slack by hand; we show where.
- Someone removes the app in Slack: we hear it (`app_uninstalled`, `tokens_revoked`), stop, and tell the admins.
- Leaving the organization (`organization_service.remove_member`) or a password reset ends the link.
- The `/privacy` page names Slack.

---

## 14. Telegram, second

Same module, same tables, same approval rules. The earlier research in short; Telegram's pages were read from Web Archive copies of 19 to 24 December.

| | Telegram | Different from Slack |
|---|---|---|
| Whose app | one bot for the whole server, made once by its owner; its key is a server setting | not per organization |
| Connecting | `t.me/<bot>?start=<code>`, about three taps, then the same question ([docs](https://core.telegram.org/bots/features#deep-linking)) | no code to copy |
| How messages arrive | Telegram calls our address, with a secret in a header, and keeps what it can't deliver for up to 24 hours ([docs](https://core.telegram.org/bots/api#getting-updates)) | a sleeping server is fine; a server without an address has to ask for messages itself |
| Several bots | one bot "listens", `bots` switches; a reply to Max's message goes to Max | no threads |
| Names | the bot's name above the text | no own names in one bot |
| Text | 4,096 characters, small HTML set; needs a converter | |
| Files | receives up to 20 MB, sends up to 50 MB ([FAQ](https://core.telegram.org/bots/faq)) | |
| Exactly once | no key and no way to look: in rare cases **twice** | |
| Speed | 1 message a second per chat, 20 a minute per group, about 30 a second in all | |

- **A Telegram bot per BotDesk bot** exists since April 2026 (managed bots). The person who taps *Create* owns the bot, and keeps its key after leaving the organization. So such a bot may serve only the member who made it.
- **Two rules only Telegram needs:** an anonymous group admin has a fake sender and counts as nobody; the bot's key is part of every address, so no error may ever contain one.
- **OpenClaw** had at least 17 advisories about Telegram, of the same kinds as in section 6.
- **Before building it:** the owner checks on the phone, on home wifi and on mobile data, whether Telegram opens and finds `@BotFather`. If not, it is not built.

## 15. WhatsApp: no

Meta lets providers of general AI assistants use its business platform only where the law forces it to: 30 EEA countries, the UK (since December 2026), Brazil and Türkiye ([Meta's page](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing/ai-providers)). It also charges per message, and a bot may write first only within 24 hours of the person's last message ([pricing](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing)). If that changes, it is one more adapter.

---

## 16. Not confirmed

**To try in a real Slack before release (we can, from here):**

- Whether an edited message keeps the bot's own name, and whether a message with a custom name can be deleted later. Slack says deleting has no provision for messages sent in someone else's name.
- Whether our mark comes back when we read a conversation, without another permission.
- What exactly a forwarded message looks like, and whether `bot_id` or `app_id` really is on messages that another app posts in a person's name. If not, those can't be told apart from typed ones.
- Whether Slack notifies the person for an answer in their thread, and for edits.
- Whether a button can be pressed from a notification or a watch.
- Whether `<!channel>` does anything inside the Markdown block, and whether Slack builds the text for notifications and screen readers from that block.
- The exact wording and order of Slack's setup pages, and whether the manifest link accepts ours as it is.
- How fast a confirmation is due over Socket Mode. The docs give 3 seconds for the other way only. Whether Slack repeats over a *new* connection isn't stated either; reading back covers it.

**From the documents:**

- Slack's pages disagree on what happens when the person who installed the app leaves: [one](https://docs.slack.dev/app-management/distribution#uninstallation) says the app is removed, [another](https://docs.slack.dev/authentication/tokens#bot) that it stays. The setup page asks for a second person as collaborator.
- Whether *Delayed Events* can be set in a manifest. I didn't find it in the reference.
- Whether Slack's own assistant can press buttons for a person.
- That a custom name can't be mentioned follows from how mentions work (by user id); no sentence says it.
- What Slack does with a workspace owner's wish to read private conversations with apps depends on the plan. I didn't look into it.

---

## 17. The first release

**Sara connects Slack once. She writes "Max, turn this list into an invoice" with a file, sees "Max is working", gets the PDF in the thread, approves a small email with a button, and Max's follow-up arrives the next morning by itself. The same chat is in BotDesk.**

In: private conversation with the app, one thread per chat, bots under their own names, text and files both ways, approvals, follow-ups and routines of those chats, *Stop*, `help`, `bots`, `approvals`, `disconnect`.
Out, and said so where it matters: channels, group conversations, voice clips, shared messages, edits, answers word by word, chats and approvals that began in BotDesk.

### Build order

Each step can be merged alone; nothing shows in the app until step 7. The shares are a judgement, not a measurement.

| | Step | Share |
|---|---|---|
| 1 | **Ground.** ADR 0061, glossary, migration, the module, Slack's calls, the fake Slack | 20% |
| 2 | **The line.** Keys saved and checked, the listener with its six rules, started and stopped with the worker | 15% |
| 3 | **Connect and in.** Codes, "who is this?", one transaction, reading back, words as commands | 15% |
| 4 | **Out.** Pump, outbox, marks, names, files out, the working line with *Stop* | 20% |
| 5 | **Approvals** | 10% |
| 6 | **Files in** | 5% |
| 7 | **Screens, docs, a security review by someone else, and a session with a real Slack** | 15% |

If time runs short, drop the pictures, the "You wrote in BotDesk" line and step 6 (then also `files:read`). Do not drop the review, reading back, or the session with a real Slack.

**After that:** 2. channels. 3. voice clips, shared messages, one-click connecting, approvals and chats that began in BotDesk. 4. Telegram, if it opens for the owner. 5. A Slack app per bot. 6. Slack's own agent look and answers word by word, on paid plans.

### Files touched

**New, `apps/api`:** `src/channels/base.py`; `src/channels/listener.py` (keeps the lines open); `src/channels/slack/` (`client.py`, `socket.py`, `reading.py`, `writing.py`, `manifest.py`); `src/models/channel.py`; `src/schemas/channel.py`; `src/services/channel_service.py` (apps, links and rights), `channel_inbox.py`, `channel_outbox.py`, `channel_cards.py`; `src/controllers/channel_controller.py`; `src/api/v1/routes/channels.py` (settings only, nothing public); one migration; `tests/channels/`; `tests/support/slack_fake.py`.

**Changed, `apps/api`:** `api/v1/router.py`; `jobs/tasks.py` (`send_to_channel`, `catch_up_channels`, `refresh_channel_apps`, `prune_channels`); `jobs/background.py` (start the listener where runs are executed, and the pump); `runtime/event_bus.py` (let one listener hear every chat); `core/config.py` and `.env.example` (only `SLACK_API_URL`, for tests); `main.py` and `worker.py` (pass the outside connection in); `services/auth_service.py` (password reset); `services/organization_service.py` (leaving); `services/push_notices.py` (don't tell twice).

**`apps/web`:** new `features/settings/slack-team-settings.tsx`, `features/settings/slack-settings.tsx` with tests, and their two pages; changed `lib/settings-places.ts`, `data/types.ts`, `data/store.ts`, `data/api/botdesk.ts`, the demo data, and the privacy page. PNG pictures of the characters.

**Docs:** ADR 0061, `GLOSSARY.md`, `docs/backend/README.md`, `docs/self-hosting/`, `docs/ROADMAP.md`, `docs/testing/slack.md`.

### Tests, with a fake Slack

The fake has two halves: Slack's calls (messages with marks, threads, files, limits) behind `httpx.MockTransport`, and a line that plays back events. It can lose an answer after accepting a message, say 429, never say `hello`, fall silent, announce a restart, and send the same thing twice. Keys in tests look like `test-slack-bot-not-real-1234`. No test talks to Slack.

- **The line:** confirm only after saving; database down means not confirmed; no `hello`; 30 silent minutes; a restart without a gap; keys replaced; a second server noticed; the worker stopping cleanly.
- **Door:** a stranger's message, press and file leave no row, run or download; another company's member with a valid code; a changed name with the same id; a former member; bots; text posted by an app in a member's name.
- **Connecting:** code used twice, expired, replaced; two people with one code; *Yes* pressed by someone else; Slack user already linked; password reset.
- **In:** the same message twice, at the same time on Postgres, and once live and once read back; edits and deletions; a link whose label lies; file too big, kept elsewhere, or at a lookalike address; a redirect that would carry the key away.
- **Out:** each row of the table in section 10; order under parallel runs; a crash between `sending` and `sent`; an answer over 12,000 characters; `<!channel>`; previews off on every message; a follow-up reaches the thread; a lost wake-up caught within a minute.
- **Approvals:** every risk class; one character too long; hidden characters; card changed since it was shown; decided in the web first; double press; another linked member; copied button data; the ready-made approval mark never sent.
- **Secrets:** neither key in any log line, error, API answer or trace.
- **Web:** nothing set up, set up but not connected, waiting, connected, broken; a member who isn't an admin; the demo.

### The screens, in words

**Settings → Team → Slack, for owners and admins.** "Let your team write to their bots from Slack. You make a small Slack app for your organization. It takes a few minutes, once." Three numbered steps on one page, each with its button or field: *1. Make the app* (opens Slack with everything filled in), *2. Paste the app key*, *3. Install it and paste the bot key*. Next to each step a small picture of where to click. Below: "Slack doesn't allow its messages to be used for training AI. Some free AI plans do that, such as Google's free Gemini. Use a plan that doesn't." Then *Check and save*.

**Saved.** "Connected to Acme. Last heard 2 minutes ago. 3 people connected." *Change keys*, *Remove Slack*.

**Wrong.** One sentence each: "That's the bot key. The app key starts with xapp." "These two keys belong to different apps." "The app is missing a permission: files. Here is how to add it." "Slack removed this app on 3 January. Install it again." "Another server is using the same keys, so some messages go missing here."

**Settings → You → Slack, not connected.** "Write to your bots from Slack. They answer there, send finished files, and ask before they act." The privacy lines of section 13. *Connect my Slack*. If the organization has no Slack yet, members read "Ask an owner to set up Slack first".

**Waiting.** The line to send, *Copy*, *Open Slack*. "Send this to BotDesk in Slack, then press Yes. It works for 10 minutes."

**Connected.** "Connected as sara.khan in Acme." A choice, "Who answers first?". A switch, on: "Let me approve small things from Slack. Big ones still open BotDesk." *Not you?* *Disconnect*.

**In Slack, first words.** "Hi Sara, I'm Ada. Write to me here like you do in BotDesk. Start a message with a bot's name to reach someone else. Send `help` for the rest."

**In Slack, an approval.**

> **Ada needs your yes: send an email**
> From: sara@acme.com
> To: omar@acme.com
> Subject: Tuesday
> Message: Hi Omar, Tuesday at 10 works. Sara
> Ada read a web page before writing this.
>
> [ Approve ] [ Deny ] [ Open in BotDesk ]

### What the owner does by hand

Names of buttons are from Slack's documentation; small differences are possible. The keys go into BotDesk's own page and nowhere else: not into a chat, a file or a screenshot.

**Before.** Have a Slack workspace where you may add apps. The free plan is enough; a new, empty workspace is best for the trial. We start BotDesk on this PC. The live server isn't needed.

**Make the app**

1. In BotDesk: *Settings → Team → Slack → Make the app*. Slack opens in the browser. Sign in if it asks.
2. Choose your workspace, press *Next*, look at the summary, press *Create*. For the trial, name it "BotDesk Test".

**The app key** (starts with `xapp`)

3. You are on *Basic Information*. Scroll to *App-Level Tokens* and press *Generate Token and Scopes*.
4. Type the name "BotDesk", press *Add Scope*, choose `connections:write`, press *Generate*.
5. Press *Copy*, and paste it in BotDesk under step 2.

**The bot key** (starts with `xoxb`)

6. On the left press *Install App*, then *Install to (your workspace)*, then *Allow*. If Slack says an admin must approve it, ask them.
7. Copy the *Bot User OAuth Token* and paste it in BotDesk under step 3.
8. In BotDesk press *Check and save*. It should say "Connected to (your workspace)".

**Two extras, for the real app**

9. On the left press *Collaborators* and add a second person you trust, so the app doesn't depend on one account.
10. In *Basic Information → Display Information* put in BotDesk's picture. We give you the file.

**Connect yourself**

11. In BotDesk: *Settings → You → Slack → Connect my Slack → Copy*. Then *Open Slack*, paste, send, press *Yes, that's me*.
12. Write to Ada, and go through the checklist in `docs/testing/slack.md` with us.

**To decide:** may members approve small things from Slack by default? I recommend yes, because that is half of the feature.

If a key was ever shown to anyone: make a new one on the same Slack page, delete the old one there, and paste the new one in BotDesk.

---

## 18. Risks, plainly

1. **Setting up is real work.** Two keys, about ten clicks, on pages made for developers. It is once per organization, but people will get stuck there. The pictures and the clear error sentences matter as much as the code.
2. **Slack recommends the other way for production.** Socket Mode has had bad days. The six rules, above all reading back, are the answer. If it still disappoints, the other way is one more part of the same adapter, not a rewrite.
3. **Whoever takes over a member's Slack account can use that member's bots** and approve small things in their name. The limits are the approval rules, the switch, *Disconnect* and the audit log.
4. **Whoever made the Slack app can see its keys** in Slack, and read the app's conversations with them. That person must be trusted. The setup page says so.
5. **New question, new chat.** Some people will write below the thread and wonder why the bot forgot everything. Watch for it in the first session.
6. **Slack keeps copies** of what bots write, under the company's rules. We can say it, not prevent it.
7. **Tricked bots.** Previews are off, but a link in an answer can still be clicked.
8. **Channels are where most teams will want this,** and where a private answer can land in front of everyone. That is why they come second, with their own review.
9. **The live server.** Slack adds little to the database, but the worker already uses up its free hours, and a bot that doesn't answer is more visible in Slack.
