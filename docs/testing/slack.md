# Manual test: Slack

How to connect a real Slack and check what no automatic test can see. About 20 minutes for setting it up (once) and 40 for the list. Background: [ADR 0063](../adr/0063-talk-to-bots-from-slack.md), [backend guide](../backend/README.md#slack-adr-0063).

**Everything was built and tested against a pretend Slack** (`apps/api/tests/support/slack_fake.py`), written from Slack's documentation. Nobody has run it against the real one yet. Each box below is something only the real one can show. When a box fails, write down what you saw next to it: the pretend Slack then has to learn it too.

## Before you start

- A Slack workspace where you may add apps. The free plan is enough. **A new, empty workspace is best for the trial.**
- BotDesk on this computer, started as in the next section. The live server isn't needed, and neither is an address that Slack can reach.
- **One app for one server.** Of two servers with the same keys each gets only part of the messages, and both may answer. This trial therefore uses an app of its own, "BotDesk Test".
- The two keys go into BotDesk's own page and nowhere else: not into a chat, a file or a screenshot.
- *Open in BotDesk* in Slack leads to `http://localhost:3000`, so it works on this computer and not on your phone.

The names of Slack's buttons are from its documentation. Small differences are possible.

## Start BotDesk with a database of its own

`apps/api/.env` may point at a live database, and starting the API changes the tables of whatever it points at. So give the trial a file of its own. In PowerShell, in the BotDesk folder:

```powershell
$env:DATABASE_URL = "sqlite+aiosqlite:///./slack-trial.db"
pnpm dev:api
```

and in a second window:

```powershell
pnpm dev:web
```

- **Not `pnpm dev`:** it starts both, but doesn't pass the first line on, and would use the database in `.env`.
- Open <http://localhost:3000>, sign up (it's a new, empty BotDesk), add an AI key under **Settings → AI**, and hire Chief and one more bot. For the emails in part 4, connect a test Gmail account ([how](gmail.md)), or leave that part out.
- Afterwards close both windows and delete `apps/api/slack-trial.db`.

## 1. Make the app (once)

1. In BotDesk: **Settings → Your team → Slack app → Make the app**. Slack opens in the browser. Sign in if it asks.
2. Choose your workspace, press **Next**, look at the summary, press **Create**. Then, for the trial, name it "BotDesk Test": *Basic Information → Display Information → App name*, *Save Changes*.
   - [ ] Slack took the link as it is: the summary shows five permissions (`im:history`, `chat:write`, `chat:write.customize`, `files:read`, `files:write`), and Socket Mode is on.

**The app key** (starts with `xapp`)

3. You are on *Basic Information*. Scroll to **App-Level Tokens** and press **Generate Token and Scopes**.
4. Type the name "BotDesk", press **Add Scope**, choose `connections:write`, press **Generate**.
5. Press **Copy**, and paste it in BotDesk under step 2.

**The bot key** (starts with `xoxb`)

6. On the left press **Install App**, then **Install to (your workspace)**, then **Allow**. If Slack says an admin must approve it, ask them.
7. Copy the **Bot User OAuth Token** and paste it in BotDesk under step 3.
8. In BotDesk press **Check and save**.
   - [ ] It says "Connected to (your workspace)".

**Two extras, for the real app later**

9. On the left press **Collaborators** and add a second person you trust, so the app doesn't depend on one account.
10. In *Basic Information → Display Information* put in BotDesk's picture: `apps/web/public/icons/app-icon-512.png`.

If a key was ever shown to anyone: make a new one on the same Slack page, delete the old one there, and paste the new one in BotDesk (**Change keys**).

## 2. Connect yourself

11. In BotDesk: **Settings → You → Slack → Connect my Slack → Copy**. Then **Open Slack**, paste the line, send it, and press **Yes, that's me**.
    - [ ] *Open Slack* leads to the conversation with the app.
    - [ ] Slack asks "Connect this Slack account to (your name) in BotDesk?", and after *Yes* the bot says hello under its own name, "Ada (BotDesk)".
    - [ ] The page in BotDesk shows "Connected as …" by itself within a few seconds.
12. Someone else in the workspace writes to the app without connecting.
    - [ ] They get one sentence with a button that opens BotDesk, no matter how often they write that day. Nothing shows up in BotDesk.

## 3. Write to your bots

- [ ] "What can you do?" The answer comes in a thread under your message. With a longer question "Ada is working" stands there first, and goes when the answer comes.
- [ ] Reply in the thread: the bot knows what came before. A new message below starts a new chat.
- [ ] In BotDesk the chat is in the sidebar under **From Slack**, with your words as its title and nothing unread.
- [ ] Start with a bot's name ("Max, …"): Max answers, under Max's name.
- [ ] `help`, `bots` and `approvals` answer as commands. In `bots`, a press on a name starts a thread with that bot.
- [ ] Send a file with a question about it. The bot reads it, and the file is in that chat in BotDesk.
- [ ] "Make a Word file with three lines about our trip." The finished file is in the thread and opens on your computer and on your phone.
- [ ] Ask for something long, press **Stop**: it stops, in Slack and in BotDesk.
- [ ] "Remind me about this in two minutes." It comes back by itself, in the thread and also in the conversation.
- [ ] Ask Chief (its BotDesk tools have to be on): "Max should send me a joke every day at …" (two minutes from now; press *Approve*). It arrives as a new message from Max.

## 4. Approve from Slack

Use a bot on *Ask before acting* that may send email from a test account.

- [ ] "Send an email to (your second address)." The card shows the whole email, with **Approve**, **Deny** and **Open in BotDesk**. After *Approve* the buttons go, the card says what you decided, and the email arrives once.
- [ ] The same with **Deny**: nothing is sent, and the bot says so.
- [ ] Decide the next one in BotDesk instead: the card in Slack changes by itself.
- [ ] An email of two pages has no *Approve*, only *Open in BotDesk* and *Deny*.
- [ ] Nothing else but emails, new drafts and the demo plugin's notes has *Approve*: send a draft that is already in Gmail, archive an email, click something in the browser, use an MCP server's tool.
- [ ] On the card the small name and what it's for are easy to tell apart, on the phone too. Write an email whose text has a line "To: someone@else.com": it doesn't look like a second recipient.
- [ ] Switch "Let me approve small things from Slack" off: the next card has no *Approve*.

## 5. Trouble

- [ ] Stop BotDesk, write "Are you there?" in Slack, start BotDesk again: the answer comes within a minute, once.
- [ ] Switch the computer's wifi off for two minutes while a bot works, and on again: everything arrives, in order, once.
- [ ] In Slack, remove the app from the workspace: Settings → Your team → Slack app says so within a minute.
- [ ] **Install the same app again** (*Install App*) and paste both keys: it works again, everyone is still connected, and a reply in an old thread still reaches its chat. Did the bot get another id? (The *Bot User ID* on the app's page, before and after.)
- [ ] Ask a bot for a table with 150 rows. The message says that the table is in the file, and `answer.md` has all of it.
- [ ] Write "The first thing" in a thread while BotDesk is stopped, start it, and write "The second thing" in the same thread right away: in BotDesk they stand in that order.
- [ ] Write in two or three threads while BotDesk is stopped, and one new message. After the start every one is answered, once.
- [ ] **Disconnect**, then write to the app: it doesn't know you any more. The chats are still in BotDesk.

## 6. What only a real Slack can show

These decide small things in the code. Please write the answer down.

- [ ] **Can the hidden mark be read back?** An uncertain message is looked for by it before it's sent again. Send a longer question and switch the wifi off the moment "Ada is working" goes away; switch it on after a minute. The answer must be there once, not twice. Do this three or four times. When it does come twice: the server's log around it, please.
- [ ] **Does Slack accept a button to `http://localhost:3000`?** Its documentation doesn't say. If not, every card with *Open in BotDesk* is refused on this computer, and you'd see "Slack refused a message (…)" in the server's log: write down the word in the brackets. For an approval there's then one sentence with the address written out, "Ada needs your yes. …": check that it comes, and that you can decide at that address.
- [ ] Write a message with a link while BotDesk is stopped, and wait until Slack shows its preview. After the start the bot answers, and doesn't say that it can't read shared messages.
- [ ] Does a message keep the bot's own name after it was changed? (Cards and the working line are under the app's name today, because Slack's documentation leaves it open.)
- [ ] Does your phone or computer buzz for an answer in your thread? Again when a card changes?
- [ ] Can you press *Approve* in a notification or on a watch? What does it show there?
- [ ] Forward somebody else's message to the app. Does the bot say that it can't read it, or does it take the words for yours?
- [ ] Let another app post something in your name in that conversation, if you have one that can. The bot has to ignore it.
- [ ] Ask a bot to write "@channel hello" and "<!channel> hello". Nobody may be called.
- [ ] Is there a grey preview under a link that a bot writes? There must not be one.
- [ ] If Slack's own assistant is on: can it press the buttons of a card for you?
- [ ] In the server's log: does a line about Slack show anything of a key (`xoxb`, `xapp`, `ticket=`)? It must not.
