# Manual test: Slack

How to connect a real Slack and check what no automatic test can see. About 20 minutes for setting it up (once) and 40 for the list. Background: [ADR 0063](../adr/0063-talk-to-bots-from-slack.md), [backend guide](../backend/README.md#slack-adr-0063).

**Everything was built and tested against a pretend Slack** (`apps/api/tests/support/slack_fake.py`), written from Slack's documentation. Nobody has run it against the real one yet. Each box below is something only the real one can show. When a box fails, write down what you saw next to it: the pretend Slack then has to learn it too.

## Before you start

- A Slack workspace where you may add apps. The free plan is enough. **A new, empty workspace is best for the trial.**
- BotDesk on this computer (`pnpm dev`), with a bot that has an AI model to answer with. The live server isn't needed, and neither is an address that Slack can reach.
- **One app for one server.** Two servers with the same keys each get only part of the messages. This trial therefore uses an app of its own, "BotDesk Test".
- The two keys go into BotDesk's own page and nowhere else: not into a chat, a file or a screenshot.
- *Open in BotDesk* in Slack leads to `http://localhost:3000`, so it works on this computer and not on your phone.

The names of Slack's buttons are from its documentation. Small differences are possible.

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
- [ ] Ask the Manager: "Max should send me a joke every day at …" (two minutes from now; press *Approve*). It arrives as a new message from Max.

## 4. Approve from Slack

Use a bot on *Ask before acting* that may send email from a test account.

- [ ] "Send an email to (your second address)." The card shows the whole email, with **Approve**, **Deny** and **Open in BotDesk**. After *Approve* the buttons go, the card says what you decided, and the email arrives once.
- [ ] The same with **Deny**: nothing is sent, and the bot says so.
- [ ] Decide the next one in BotDesk instead: the card in Slack changes by itself.
- [ ] An email of two pages has no *Approve*, only *Open in BotDesk* and *Deny*.
- [ ] Switch "Let me approve small things from Slack" off: the next card has no *Approve*.

## 5. Trouble

- [ ] Stop BotDesk, write "Are you there?" in Slack, start BotDesk again: the answer comes within a minute, once.
- [ ] Switch the computer's wifi off for two minutes while a bot works, and on again: everything arrives, in order, once.
- [ ] In Slack, remove the app from the workspace: Settings → Your team → Slack app says so within a minute. Install it again and paste both keys: it works again, and everyone is still connected.
- [ ] **Disconnect**, then write to the app: it doesn't know you any more. The chats are still in BotDesk.

## 6. What only a real Slack can show

These decide small things in the code. Please write the answer down.

- [ ] Does a message keep the bot's own name after it was changed? (Cards and the working line are under the app's name today, because Slack's documentation leaves it open.)
- [ ] Does your phone or computer buzz for an answer in your thread? Again when a card changes?
- [ ] Can you press *Approve* in a notification or on a watch? What does it show there?
- [ ] Forward somebody else's message to the app. Does the bot say that it can't read it, or does it take the words for yours?
- [ ] Let another app post something in your name in that conversation, if you have one that can. The bot has to ignore it.
- [ ] Ask a bot to write "@channel hello" and "<!channel> hello". Nobody may be called.
- [ ] Is there a grey preview under a link that a bot writes? There must not be one.
- [ ] If Slack's own assistant is on: can it press the buttons of a card for you?
- [ ] In the server's log: does a line about Slack show anything of a key (`xoxb`, `xapp`, `ticket=`)? It must not.
