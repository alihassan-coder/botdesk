# ADR 0064: What a page wants to send waits for a person

**Status:** accepted, built, **switched off** on every server (`BROWSER_ON_OWN_COMPUTERS`) until a review of it says yes · 2026-12-26 · replaces parts of [ADR 0058](0058-a-browser-on-your-own-computer.md) (below) · builds on [ADR 0004](0004-tool-execution-idempotency.md), [ADR 0040](0040-local-turns-wait-and-resume.md) and [ADR 0056](0056-always-allow-on-your-own-computer.md)

## Context

A bot that works on your computer has a browser window of its own there, with your sign-ins in it (ADR 0058). Three reviews found new ways round its guard, on ordinary pages with a real Chrome. The guard guessed from words what a press would do, put that on a card, pressed after the yes, and hoped that nothing had changed. A card said $51.25 and $512.50 was ordered; "Next" registered somebody for an event.

More words and more comparing don't end that. The page decides what a press does. Only the request says what it did.

## Decision

**While the bot has the window, nothing that can change something leaves the browser before a person has seen it. A yes lets exactly the held request go, not another press.**

1. **What is held.** Every request a page starts other than GET, HEAD and OPTIONS, every form that's sent, and every message on an open line (WebSocket), from pages, frames, windows and workers. A request that says it's something else (`_method`, `X-HTTP-Method-Override`) counts as what it says. No words in an address make one harmless. Without a question go only:
   - GraphQL whose document is there and has only queries in it;
   - counting visitors at firms on a list. What looks like counting on the site's own host is refused without a word, and the page goes on;
   - a consent service on a list, for the most private choice of a cookie notice, and never for a bare Confirm or Save;
   - a message that only keeps a line open ("ping").
2. **The bot presses, the page stops there, the person is asked.** Nobody is asked before the press. The card has a picture of the window right before the press with the pressed thing outlined, the address, and all that's in the request: form fields, JSON names and values, names of files. What can't be read is said ("The page sends 3 KB we can't read."). A yes sends the held bytes unchanged. A no fails the request, and the bot reads what the person wrote. What comes together from one press is one card, and goes together or not at all.
3. **The website never speaks as BotDesk.** What it wrote (on the button, around it, in its own "Are you sure?") stands in a part of its own on the card, marked as its words. One exception, so that a list of approvals can be told apart: the title names what's pressed (`Click the "Place order" button`), in quotes that nothing in it can end, at most 60 characters.
4. **A page that doesn't wait.** When it gave up meanwhile, a yes sends nothing and says so. The bot may press again, and the very same request (method, address, body) then goes without a second question, once, for two minutes. When that fails a second time the person is told that this site doesn't wait, and the window is theirs to press it themself.
5. **"Always let this address through on this site"** covers one method and path, for one bot on one computer, and the operation when the request names one in a field of its own (`op: read`). It isn't offered when the press or the address has a final word, when something can't be read, or when an amount, a recipient or words the bot typed go along. It stands with the bot's other rules, where it can be taken back.
6. **What's asked before.** Words that go into a page (one card for a whole form), an address that acts by being opened (`/confirm`), and keeping a file. Always allow on a site covers opening and typing there, never what's sent.
7. **Loading a page.** Many sites load what they show with a POST. So in a tab where the bot has pressed and typed nothing yet, a page may send POST in the background. PUT, PATCH, DELETE, what's dressed up as one, and forms are refused. It ends for good with the first press or typing in that tab. That's how a bot reads a mail or a list by its address without a card.
8. **What follows no press is refused,** and the bot hears it once per page. What a page sends all the time by itself isn't taken for a press's either. One press brings five cards at most.
9. **The person at the keyboard comes first.** While they type or move the mouse in the window, asked to or not, every call of the bot is refused until 15 seconds of quiet, and after "ask the person" until the next turn. What they typed there never leaves the app: not on a card, in the page's text, in a picture or in a log. Passwords, cards and codes are always covered, whoever filled them in. What a site filled in itself is shown.
10. **When BotDesk ends, so does the browser.** Chrome sends what it held when the app that held it is gone. A small program beside it ends that Chrome, and only that one (by its process id and when it started), if the app is killed or crashes.
11. **The picture is private.** It's kept with its approval, given only to whoever may decide it, and deleted with it.
12. **The browser's folder is closed to agents.** A question to read or change what's in `bots-browsers` is a no that nobody is asked about, and Claude Code is told to keep out of it even where it doesn't ask.

The server knows six new kinds (`site-open`, `site-read`, `site-type`, `site-final`, `site-send`, `site-save`) under a new name (`browserHolds`). The old ones (`browse…`) are always refused, so an app from before this can't use its browser with a new server.

**Full access never asks,** as everywhere ([ADR 0030](0030-full-access-security-level.md)): choosing it is a yes to everything in advance, and that includes what pages send.

### What it replaces in ADR 0058

| There | Now |
| --- | --- |
| Point 3, "click, choose" ask before; pay, order, send by their words | A press asks nothing; what it sends does |
| Point 4, always allow covers clicking and choosing | It covers opening and typing. Sending has a rule of its own, for one address |
| Point 5, final steps are found by their words, and what isn't final may not send | Words no longer decide what may be sent. They only add questions: what's only read for a final press waits, too |
| Point 9, a yes counts for a step, and the page is compared before it | A yes counts for the held bytes |
| Point 10, a page may go on by itself while the person has the window | The same, and the bot is out of it meanwhile |

The rest of it stands.

## How many questions

Counted in tests, at Ask before acting, on a site with no rules yet:

| What | Aim | Counted |
| --- | --- | --- |
| Book a table: six fields, the time chosen with buttons | 2 | 2 |
| Search, and read three products | 1 | 1 |
| Answer a mail | 2 | 2 |
| Answer a mail in a webmail where everything goes to one address | 2 | 3 the first time, 2 once reading is let through |

An order in steps asks at each step. There's no shortcut, because each step sends something.

## What we didn't choose

- **Pressing again after the yes.** The second press can do something else than the first. That was the fault of the old way.
- **Harmless by its address** (`/cart`, `/search`). `POST /api/events/42/register` came from a button called "Next".
- **Letting a site through as a whole.** A webmail's one address reads mails and sends them.
- **Holding what's read, too.** A page is made of hundreds of such requests, and a card for each would end in yes to everything.

## Found by the fourth review, not fixed yet: it stays off

The fourth review (2026-12-26) tried it in a real Chrome. About 25 other ways out held, and an app that was killed sent nothing. These ten didn't hold, and `BROWSER_ON_OWN_COMPUTERS` stays off until they're fixed and looked at again.

1. **A page can pass itself off as the person.** `execCommand('insertText')` after the press counts as somebody typing, and the POST that follows goes without a card.
2. **A tab that's closed can send:** a beacon from `pagehide` after `browser__back`, and `fetchLater`.
3. **A no doesn't last.** An app that keeps unsent changes sent the refused one from a new tab. And a press in one tab went out through another that the bot hadn't touched (point 7 looks at each tab by itself).
4. **Background Fetch isn't held.**
5. **Ordered twice.** The person orders in the window while the card waits, and a later yes orders again. And a click within 500 ms of the bot's scrolling was taken for the bot's.
6. **A card can hide what matters:** recipients shown as "A long code", also in a mail in Japanese; all that comes after a body of 12,000 characters; a total, covered because the person had typed "12"; a whole mail, covered for one IBAN; and the bot's own mail, called typed by a person.
7. **One yes, two orders.** The same request sent twice goes out twice after one yes.
8. **"Ping" is too wide.** More than a message that keeps a line open passes for one.
9. **Words a person typed get out:** in the address after a form sent with GET, and in the page's own `confirm`.
10. **The quotes in the title can be imitated** with other quote characters.

Nobody has tried yet: the computer asleep, the network gone, a real mouse beside the bot, and Claude Code with the browser's folder closed to it. The counts for answering a mail and booking a table are from tests, not from real sites.

## What stays open

- **A GET that changes something.** Such a site breaks the web's rules, but there are some. An address that sounds like it waits; that's a guess by words, the only one left that can miss something.
- **A page that acts with a POST or a message just because it was opened,** in a new tab. Point 7 lets it. Opening an address that sounds final asks first.
- **Counting firms and consent services on the lists** get what a page sends them.
- **What can't be read is only named.** Some sites pack all they send. The picture and the button are all a person has then, and "always" isn't offered.
- **A card shows what is sent, not what the site makes of it.** `id: 1041` may be another invoice than the person thinks. The picture and the words around the button help.
- **After the person pressed something themself,** the page may send until the bot's next step.
- **A site's shared worker** can't tell which tab asked it. While the bot works, what it sends counts as the bot's.
- **Other ways out than requests and WebSockets** (WebTransport, WebRTC data) are taken from pages. A site that needs them doesn't work there.
- **A page that notices** that its line is watched can refuse to work.
- **Only the app's own browser is held.** What an agent does with a command, or with a browser it starts itself, asks as a command does.
- **On Codex and others an agent's reading isn't always asked about,** so for them point 12 only holds where they ask. A program the person runs could read the folder, as with their own Chrome's.
- **Not tried yet:** real sites, a person's real mouse beside the bot, and macOS.
