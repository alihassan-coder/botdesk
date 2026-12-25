# ADR 0058: A bot uses websites in a browser on your own computer

**Status:** accepted · 2026-12-25 · builds on [ADR 0017](0017-files-browser-and-computer.md), [ADR 0036](0036-local-agents-use-botdesk-tools.md) and [ADR 0056](0056-always-allow-on-your-own-computer.md); changes ADR 0041 (Found in review: clicks on websites) for this browser only

## Context

Most of what people do all day happens on websites with a sign-in and no way for a bot to connect: a supplier's portal, a booking system, a bank's statements page, a school's site. BotDesk's own browser (ADR 0017) runs on the server. There a sign-in means giving a server your session, sites refuse it because it comes from a data centre, and the live site has none.

A person's own computer has all that's missing: their connection, a real browser, and a person who can type the password. And with a local agent (ADR 0033) the bot already works there.

## Decision

**A bot that works on your computer gets a browser window of its own there. You sign in to the sites it needs, in that window, yourself.**

1. **The browser is the one you have** (Chrome, Edge, Brave or Chromium), started by the BotDesk app with **a profile of its own for each bot**. Your own windows, history, extensions and sign-ins aren't in it. The app speaks to it over a pipe that no other program can open, never a port.
2. **The agent gets tools, not the browser**: open, read, follow, search, click, type, choose, back, picture, and *ask the person*. It sees a page as text with numbered things to use, like in ADR 0017.
3. **The app says what is about to happen, the server decides**, like for everything an agent does here:

   | What | Counts as | Ask before acting | Autonomous |
   | --- | --- | --- | --- |
   | Read what's there, follow a link | reading | goes on | goes on |
   | Open an address the agent wrote, search | reading that can carry words out | asks after outside text | asks after outside text |
   | Click, type, choose | a change outside | asks | asks after outside text |
   | Pay, order, send, post, delete, sign | can't be taken back | asks | asks |

   Every page is outside text, so in practice the last two columns are the same. Read only bots only read. Full access never asks, as everywhere.
4. **"Always allow on this site"** makes it usable: for one bot, one site, on one computer. It covers opening addresses there, searching, clicking, typing and choosing, also after outside text. **It never covers the last row.** That's what ADR 0041 stopped: one tick that covered every click on every site, "Place order" included.
5. **What can't be taken back** is recognised by the app: the words on the button in many languages, a form that gets sent, Enter in anything but a search, any button on a page about paying, and the agent saying so itself. "Are you sure?" from the page gets a yes only after a person's yes.
6. **Passwords, cards and codes are never typed by a bot**, at any level. It brings the window to the front, says what to do, and goes on when the person writes back.
7. **Sign-ins are kept and can be forgotten.** They stay in the bot's profile, so nobody signs in twice. "Forget sign-ins" in Settings clears them for all bots on that computer, and so does unlinking it, so the next person who links it finds none.
8. **A link is opened, never clicked.** A page can make a click on a link do anything, and following one asks nobody.
9. **What was approved is what's done.** A card names the thing by its own words on the page. Right before the click it's looked up again: on another page, or with other words, nothing happens.

## What we didn't choose

- **The person's own Chrome**, through an extension or a debugging port. It has every sign-in the person has. One hostile page would reach all of them.
- **A list of allowed sites up front.** People don't know it beforehand. The card asks at the moment it matters.
- **Hiding that it's a bot.** We don't pretend to be a person or solve puzzles. A site that doesn't want bots says so, and the bot tells the person.

## Known limits

- **Only bots that work on a computer have it.** A bot with an API key, or one whose computer is off, doesn't. Sending single steps from the server to the app would fix that; it's the next step.
- **An always-on computer run by the `botdesk` command** ([ADR 0052](0052-bots-that-work-while-your-laptop-is-closed.md)) doesn't have it yet: nobody is there to sign in. Its bots use the server's browser.
- **An allowed site can have pages others write on** (a marketplace's messages, a wiki). What's written there can steer a bot that may use that site without asking, on that site only. Sending, paying and deleting still ask.
- **Files can be downloaded, not uploaded** to a site yet.
- **"Can't be taken back" is a good guess, not a proof.** A button in a language we don't list, or with only a picture on it, counts as an ordinary click. With no words on it, it isn't clicked at all. Without "always allow" every click asks anyway.
- **Frames from other sites** (some cookie notices, card forms, puzzles) aren't seen. What's behind one isn't clicked.
- **The profile is a folder on the computer.** Like your own Chrome's, a program you run there could read it. An agent's commands ask first.
