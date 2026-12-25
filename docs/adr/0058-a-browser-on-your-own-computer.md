# ADR 0058: A bot uses websites in a browser on your own computer

**Status:** accepted, **switched off** (`BROWSER_ON_OWN_COMPUTERS`, see the end) · 2026-12-25 · builds on [ADR 0017](0017-files-browser-and-computer.md), [ADR 0036](0036-local-agents-use-botdesk-tools.md) and [ADR 0056](0056-always-allow-on-your-own-computer.md); changes ADR 0041 (Found in review: clicks on websites) for this browser only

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
   | Read what's there, follow a link on the same site or among a search engine's results | reading | goes on, 20 links a request | goes on, 20 links a request |
   | Follow a link to another site | reading where the page chose | asks after outside text | asks after outside text |
   | Open an address the agent wrote, search | reading that can carry words out | asks after outside text | asks after outside text |
   | Click, type, choose | a change outside | asks | asks after outside text |
   | Pay, order, send, post, delete, sign | can't be taken back | asks | asks |

   Every page is outside text, so in practice the last two columns are the same. An address a person wrote in the chat never asks. After 20 links in one request it asks for each (ADR 0037). Read only bots only read; to another site they go when it's a search engine's result or a person wrote the address. Full access never asks, as everywhere: choosing it is a yes to all of it in advance.
4. **"Always allow on this site"** makes it usable: for one bot, one site, on one computer. It covers opening addresses there, searching, clicking, typing and choosing, also after outside text. **It never covers the last row.** That's what ADR 0041 stopped: one tick that covered every click on every site, "Place order" included.
5. **What can't be taken back** is recognised by the app: the words on or in the button, option or link in many languages, however they're spelled (look-alike letters, spaces, hidden characters); an address that acts by itself (`/logout`, `/confirm`); a form that gets sent; Enter in anything but a search; any button on a page about paying; and the agent saying so itself. A search box or a form counts as a search only when it's one by its marks and its form fetches: one that posts never is. "Are you sure?" from the page gets a yes only after a person's yes. **The card of such a step shows all the bot filled in**, so "Send" shows the message, never cut. What's too long for a card isn't done.
6. **Passwords, cards and codes are never typed by a bot**, at any level: fields named so in 13 languages, short number fields beside words like "code", and any text that is a card number or an IBAN, whatever the field. It brings the window to the front, says what to do, and goes on when the person writes back. The card names the site the app sees there, not the one the agent says.
7. **Sign-ins are kept and can be forgotten.** They stay in the bot's profile, so nobody signs in twice. "Forget sign-ins" in Settings clears them for all bots on that computer, and so does unlinking it. Beside the profiles stands which linked computer (so, which person) they belong to. Anyone else's, or ones that should be gone and couldn't be deleted, are cleared before a browser opens, and none opens until that worked.
8. **A link is opened, never clicked.** A page can make a click on a link do anything. It's opened from its page, so a site sees where the visit came from, as it would from a click.
9. **What was approved is what's done.** A yes counts for one step, once, on the document it was asked about: the same address and the same loaded page. Right before the click it's looked up again: on another page, with other words or other things filled in, nothing happens. What only changes behind the `#`, or a page that draws itself anew, is the same page. A question sent again under the same number with anything else in it is refused.
10. **A step stays where it was allowed.** Until the next one, the page stays on the sites the question was about (with or without `www.`). Anything else that would lead away (a redirect, a form, a script, a new tab) is stopped, and the bot hears where it led and may ask for that. Two exceptions: a person said yes to this very step, or nothing from outside could have led to it. **Into the person's own network nothing leads by itself**, also not after a yes for something else: an address there is asked with that address. Nothing is pressed or typed while the page is leaving, or under another site's frame.
11. **A file is taken only when the bot just did something for it**, up to 100 MB, stopped while it downloads. It gets Windows' mark of the web, and what's in it is outside text for every later turn (`from-the-web`).
12. **A question can wait as long as a person needs.** After a few minutes the turn is put aside and its agent ended, as for every question (ADR 0040); the browser stays open for an hour. The yes then counts when the page is still the same one.

## What we didn't choose

- **The person's own Chrome**, through an extension or a debugging port. It has every sign-in the person has. One hostile page would reach all of them.
- **A list of allowed sites up front.** People don't know it beforehand. The card asks at the moment it matters.
- **Hiding that it's a bot.** We don't pretend to be a person or solve puzzles. A site that doesn't want bots says so, and the bot tells the person.

## Known limits

- **Only bots that work on a computer have it.** A bot with an API key, or one whose computer is off, doesn't. Sending single steps from the server to the app would fix that; it's the next step.
- **An always-on computer run by the `botdesk` command** ([ADR 0052](0052-bots-that-work-while-your-laptop-is-closed.md)) doesn't have it yet: nobody is there to sign in. Its bots use the server's browser.
- **An allowed site can have pages others write on** (a marketplace's messages, a wiki). What's written there can steer a bot that may use that site without asking, on that site only. Sending, paying and deleting still ask.
- **Files can be downloaded, not uploaded** to a site yet.
- **"Can't be taken back" is a good guess, not a proof.** A button in a language we don't list, or whose words say something else than it does, counts as an ordinary click. With no words on it, it isn't clicked at all. Without "always allow" every click asks anyway. It errs on asking: a row whose text has "order" in it asks as if it ordered.
- **Frames from other sites** (some cookie notices, card forms, puzzles) aren't seen. What's behind one isn't clicked. Where such a frame goes later, by itself, isn't stopped.
- **What a page fetches without going anywhere** (pictures, scripts, requests in the background) isn't checked: that's Chrome's to guard, as in your own window. And an address counts as in the person's network by what it says: a public name that leads there isn't recognised.
- **While the person has the window** (after "ask the person") the page goes where they take it.
- **After an hour, or once the app was closed**, a yes finds no page any more: the bot opens it again and asks again.
- **The profile is a folder on the computer.** Like your own Chrome's, a program you run there could read it. An agent's commands ask first.

## Switched off until these are fixed

The second review (2026-12-25, commit `e3ade581`) found that the promise "what was approved is what's done" doesn't hold yet. The code is in `main`; the server offers it to no bot until `BROWSER_ON_OWN_COMPUTERS=true`.

1. **A yes to one item can act on another.** The list changed while the card waited: Delete was approved for one row and pressed for the next one. The row or heading belongs on the card, and is compared before the press (`tools.ts`).
2. **The card can hide what is sent:** text the page's address filled in, fields a wizard took away, a second page that only says Confirm (`page.ts`).
3. **"Ask the person" lifts the guard on the person's own network** also when nobody is there and the page moves by itself (`window.ts`).
4. **With "Always allow", some final steps go unasked:** a dropdown or a checkbox that sends its form, "OK" in a page's own dialog, words like "Refund" and "Revoke".
5. **A choice in a dropdown that went out can be reported as not done,** which invites a second one.
6. **An approved address may lead on to another site's `/confirm`,** and so may a search result.
7. **A switch per bot, off by default,** belongs to it. And fewer needless questions: "Accept all", "Apply", "Cancel" and every single field of a form ask today.
