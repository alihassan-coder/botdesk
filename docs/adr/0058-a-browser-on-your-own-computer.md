# ADR 0058: A bot uses websites in a browser on your own computer

**Status:** accepted, **switched off** on every server (`BROWSER_ON_OWN_COMPUTERS`) after three reviews: don't switch it on (see the end) · **what asks and when is replaced by [ADR 0064](0064-what-a-page-wants-to-send-waits-for-a-person.md)** · 2026-12-25, changed 2026-12-26 · builds on [ADR 0017](0017-files-browser-and-computer.md), [ADR 0036](0036-local-agents-use-botdesk-tools.md) and [ADR 0056](0056-always-allow-on-your-own-computer.md); changes ADR 0041 (Found in review: clicks on websites) for this browser only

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
   | Close a dialog, turn to the next picture, open an empty reply, refuse a cookie notice | reading, as long as the page sends nothing for it | goes on | goes on |
   | Click, type, choose, fill in a form | a change outside | asks, once for the whole form | asks after outside text |
   | Pay, order, send, post, delete, sign | can't be taken back | asks | asks |

   Every page is outside text, so in practice the last two columns are the same. An address a person wrote in the chat never asks. After 20 links in one request it asks for each (ADR 0037). Read only bots only read (closing a notice included); to another site they go when it's a search engine's result or a person wrote the address. Full access never asks, as everywhere: choosing it is a yes to all of it in advance.
4. **"Always allow on this site"** makes it usable: for one bot, one site, on one computer. It covers opening addresses there, searching, clicking, typing and choosing, also after outside text. **It never covers the last row.** That's what ADR 0041 stopped: one tick that covered every click on every site, "Place order" included.
5. **What can't be taken back** is recognised by the app: the words on or in the button, option or link in many languages, however they're spelled (look-alike letters, spaces, hidden characters); an address that acts by itself (`/logout`, `/confirm`); a form that gets sent; Enter in anything but a search; any button on a page about paying; and the agent saying so itself. A search box or a form counts as a search only when it's one by its marks and its form fetches: one that posts never is. "Are you sure?" from the page gets a yes only after a person's yes. **The card of such a step shows all that goes along with it**, whoever filled it in, so "Send" shows the message, never cut; and what the page says around it. What's too long for a card isn't done. And because words can mislead, **what isn't final may not send**: a form, or a request after a dropdown, a date or a tick box, is stopped before it leaves, and asked about as final.
6. **Passwords, cards and codes are never typed by a bot**, at any level: fields named so in 13 languages, short number fields beside words like "code", and any text that is a card number or an IBAN, whatever the field. It brings the window to the front, says what to do, and goes on when the person writes back. The card names the site the app sees there, not the one the agent says.
7. **Sign-ins are kept and can be forgotten.** They stay in the bot's profile, so nobody signs in twice. "Forget sign-ins" in Settings clears them for all bots on that computer, and so does unlinking it. Beside the profiles stands which linked computer (so, which person) they belong to. Anyone else's, or ones that should be gone and couldn't be deleted, are cleared before a browser opens, and none opens until that worked.
8. **A link is opened, never clicked.** A page can make a click on a link do anything. It's opened from its page, so a site sees where the visit came from, as it would from a click.
9. **What was approved is what's done.** A yes counts for one step, once, on the document it was asked about: the same address and the same loaded page. Right before the click it's looked up again: on another page, in another row, with other words, or with other things filled in or written around it, nothing happens. What only changes behind the `#`, or a page that draws itself anew, is the same page. A question sent again under the same number with anything else in it is refused.
10. **A step stays where it was allowed.** Until the next one, the page stays on the sites the question was about (with or without `www.`). Anything else that would lead away (a redirect, a form, a script, a new tab) is stopped, and the bot hears where it led and may ask for that. Two exceptions: a person said yes to this very step, or nothing from outside could have led to it. **Into the person's own network nothing leads by itself**, also not after a yes for something else, nor while the person has the window: an address there is asked with that address. **An address that acts by being opened** (`/confirm`) is stopped in the same way, wherever it is. Nothing is pressed or typed while the page is leaving, or under another site's frame.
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
- **What a page fetches without going anywhere** (pictures, scripts, requests in the background) isn't checked: that's Chrome's to guard, as in your own window. An address counts as in the person's network by its name, or when this computer finds that name there. A name that leads somewhere else a moment later would get past that.
- **While the person has the window** (after "ask the person") they go where they like in it, and so does the page, but for their own network.
- **After an hour, or once the app was closed**, a yes finds no page any more: the bot opens it again and asks again.
- **The profile is a folder on the computer.** Like your own Chrome's, a program you run there could read it. An agent's commands ask first.

## What the second review found, and what was done about it

The second review (2026-12-25, commit `e3ade581`) found that "what was approved is what's done" didn't hold. Each of the cases it showed was fixed (2026-12-26), with a test that failed before, nearly all on a real Chrome. **The third review found other ways round the same guard (below), so read this table as what was built, not as what holds.** The tests: `browser-yes`, `browser-card`, `browser-reach-person`, `browser-final` and `browser-questions` in `apps/desktop/tests/local-agents/`, and `test_browser_of_a_computer.py` in the API.

| Found | Now |
| --- | --- |
| A yes to one item acted on another: Delete was approved for one row and pressed for the next | The card names the row or dialog, the heading above it, and which one it is of several that read the same. The app keeps its own hold of the element, which the page can't move. It's compared with all of that before the press, and once more when the mouse goes down, before the page hears of it. Different in anything: nothing is done |
| The card hid what's sent: what an address had filled in, a field a wizard took away, a second page that only says Confirm | The card shows everything that goes along, whoever filled it in, and what the bot filled in on pages before. What can't be read (a password, another page's window, a part a page keeps to itself) is named as not shown. A person agrees to what the page says around the button, too |
| "Ask the person" lifted the guard on the person's own network, also for a page that moves by itself | While the person has the window, an address in their network opens only when they write it in the address bar, or go on from there. A public name that leads inside counts as inside |
| With "Always allow", final steps went unasked: a dropdown or a tick box that sends its form, "OK" in a page's own dialog, "Refund", "Revoke" | What isn't final may not send. The app stops such a request at the browser's door, puts the field back, and says so. The next try is asked as final. "OK" and "Yes" are as final as what their dialog says and what opened it. More words, in all the languages |
| A choice in a dropdown that went out was reported as not done | From the moment a step begins, whatever goes wrong is "may have been done": only what surely didn't happen is called that (ADR 0004) |
| An approved address, or a search result, led on to another site's `/confirm` | An address that acts by being opened opens only when it's the one that was asked about, or when a final step ends there on its own site. Any other is stopped, and the bot can ask with that address |
| No switch per bot | "Use websites in a browser on this computer", in the settings of a bot that works on one. Off for every bot. Owners, admins and whoever made the bot switch it on (as for the bot's own account in an app); anyone who edits the bot switches it off, and that counts from the next step |
| Questions nobody needs | One card for a whole form. None for a cookie notice, Cancel, Close, Back, Next, or a Reply that only opens an empty box, as long as the page sends nothing for it |

How many questions, at Ask before acting on a site that isn't always allowed: book a table with six fields 2 (was 8); search and read three products 1 (was 2); answer a mail 2 (was 3).

**What stays open.** With the first three, a site that's built that way can send something nobody was asked about:

- **A page can send where the app can't see it:** over a connection that's open already (WebSocket), or from a worker in the background. A form and an ordinary request can't.
- **A page that saves more than 5 seconds after a change** isn't connected with the change any more.
- **Text that saves itself while it's typed,** like a draft, isn't stopped: only dropdowns, dates and tick boxes are.
- **A page whose own text changes while the card waits** (other than a number that ticks, like a clock) makes the bot ask again.
- **A site that lies about its own buttons** can do anything with a press, as with yours.

## Why it stays switched off: the third review

The third review (2026-12-26, commit `849b8519`) said no, and proved it on ordinary pages with a real Chrome:

1. **Requests that change something were taken for harmless by words in their address.** "Next" on an event's page sent `POST /api/events/42/register` with nobody asked, also for a bot that may only read. On an always allowed site a dropdown sent `PATCH /api/events/42`, and a tick box `DELETE /api/list/42` (`steps.ts`: `COUNTS`, `READS`).
2. **Still the wrong row.** The bot ticked invoice 1042. The card for Delete said only "Select: Yes" and "1 selected". The list moved while the card waited, and 1041 was deleted (`scripts.ts`).
3. **The card leaves things out without a word, and the page can change them after the yes:** a long cart (the total went from $51.25 to $512.50, the address to another one, and it was ordered); choices made with buttons (19:00 became 21:30); what's in an open shadow DOM; a "To" that stands outside the form; the button's own words ("Donate $500 every month" labelled "Donate", or cut at 80 characters).
4. **The amount changed under the mouse,** from $51.25 to $512.50, and was ordered: numbers outside rows aren't compared.
5. **The person at the keyboard isn't noticed.** After "ask the person" the same turn went on at once, moved the cursor, and the rest of a password landed in a Note field. When a person types without being asked, nothing notices. And what they typed themselves (a maiden name, a memorable word, a security answer) went onto the next card.
6. **Words that weren't on the list:** "Grant access", "Log in" and "Continue as Ali" each sent a POST as an ordinary click on an always allowed site. Also Register, Join, Make public, Release funds, Redeem, Clear all.
7. **A checkout was taken for a cookie notice:** on `cookies.example.com`, "Your box: 12 chocolate chip cookies, $30" and Confirm sent `POST /api/checkout` with nobody asked.
8. **The app of before this work must not go out:** 0.5.0 is made only from a `main` that has it ([HANDOFF](../HANDOFF.md), section 8).

Smaller: "Next" and "Back" go on 25 times without a question; Back opens a page the person was on before, asked about only as reading the shop; words of the page can pose as BotDesk's in a card's title; an agent's own file reading isn't stopped at the folder with the browser profiles.

**What follows from it.** Three reviews found new ways round one idea: guess from words what a press will do, describe it on a card, press after the yes, and hope that nothing changed. More words and more comparing won't end that. The page decides what a press does; only the request says what it did. So the next version holds what a page wants to send until a person has seen it, and a yes lets exactly that go. That's [ADR 0064](0064-what-a-page-wants-to-send-waits-for-a-person.md). The switch stays off until a review of it says yes.
