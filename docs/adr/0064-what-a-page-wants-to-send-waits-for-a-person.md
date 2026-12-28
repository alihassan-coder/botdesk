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
   - a message that is exactly one of those that keep a line open ("ping", `{"type":"ping"}`). With a word more in it, it's held.
2. **The bot presses, the page stops there, the person is asked.** Nobody is asked before the press. The card has a picture of the window right before the press with the pressed thing outlined, the address, and all that's in the request: form fields, JSON names and values, names of files. What can't be read is said ("The page sends 3 KB we can't read."). Who gets it, how much, and what it is come first and stay whole. A long text is shortened in the middle, with how much of it isn't shown, and never what comes after it. Only the part is covered that has to be: an account number up to its last four, the words a person typed. A yes sends the held bytes unchanged. A no fails the request, and the bot reads what the person wrote. What comes together from one press is one card, and goes together or not at all.
3. **The website never speaks as BotDesk.** What it wrote (on the button, around it, in its own "Are you sure?") stands in a part of its own on the card, marked as its words. One exception, so that a list of approvals can be told apart: the title names what's pressed (`Click the "Place order" button`), in quotes that nothing in it can end, at most 60 characters.
4. **A page that doesn't wait.** When it gave up meanwhile, a yes sends nothing and says so. The bot may press again, and the very same request (method, address, body) then goes without a second question, once, for two minutes. One yes is for one of each: a page that sends the same twice needs another. When that fails a second time the person is told that this site doesn't wait, and the window is theirs to press it themself.
5. **"Always let this address through on this site"** covers one method and path, for one bot on one computer, and the operation when the request names one in a field of its own (`op: read`). It isn't offered when the press or the address has a final word, when something can't be read, or when an amount, a recipient or words the bot typed go along. It stands with the bot's other rules, where it can be taken back.
6. **What's asked before.** Words that go into a page (one card for a whole form), an address that acts by being opened (`/confirm`), and keeping a file. Always allow on a site covers opening and typing there, never what's sent.
7. **Loading a page.** Many sites load what they show with a POST. So on a site where the bot has pressed and typed nothing yet, a page may send POST in the background. PUT, PATCH, DELETE, what's dressed up as one, and forms are refused. That's how a bot reads a mail or a list by its address without a card. It ends with the bot's first press or typing on that site, for the whole site (`example.com` with all its hosts, by Chrome's own list) and in every tab, the person's own too, until the browser closes. A page that stays empty then can be opened with `ask_to_load`: what it wants to send to load goes on a card, and "always let this address through" is offered there.
8. **What follows no press is refused,** and the bot hears it once per page. So is all a tab sends as it closes. What a page sent by itself before the bot did anything there, all the time or as it loaded, goes on, without a question and without holding the site later: a list of mails still opens after a press. For that it has to be the same to the letter: method, address, headers and the names of the fields, and only times and counters may differ in the values. Anything else counts as the bot's, and so does what only begins with its press. Right after a press the page must have sent the same more than once before, whatever the button says: what a page did once as it loaded, a press can do again. What a press sends within two seconds is one card, a repeat of what got a yes isn't asked about again but refused, and one press brings five cards at most.
9. **A no lasts, and only a yes to the same thing ends it.** What was refused never goes by itself, from any tab or worker, whoever clicked, and no rule lets it through. A yes to something else on that site changes nothing about it, nor does a yes to `ask_to_load`.
   - When the bot's press brings it up again, its card says "You said no to this before."
   - When a real press of the person is followed by it, the app asks them there and then, outside the page: "You said no to this before: DELETE shop.example.com/items/7. Send it now?" "Don't send" is what's chosen, and what Escape does. "Send it" lets that one go, once, and the no is over. There's one question at a time, and none again for the same thing until they really press again.
   - Where there's no window to ask in (the `botdesk` command), it waits, and the card comes with the bot's next step.
   - A new time, a counter (`tries: 2`) or a long code doesn't make another request of it. A small number that has no known name may: then it's asked about as "something like this".
   - What nobody answered isn't a no. It goes with the person's own press on the very thing the bot had pressed; after any other press the app asks, because pages retry by themselves a moment later.
   - A site where something was refused, or where a press with final words sent nothing at all, or where a closing tab wanted to send something, holds from the start the next time the browser opens, for 30 days. For that the browser's folder keeps the site's name and a fingerprint of each refused request, hashed with a random salt from the same file. It goes when the sign-ins go.
10. **The person at the keyboard comes first.** While they type or move the mouse in the window, asked to or not, every call of the bot is refused until 15 seconds of quiet, and after "ask the person" until the next turn. What they typed there never leaves the app: not on a card, in the page's text, in a picture or in a log. Passwords, cards and codes are always covered, whoever filled them in. A code typed into several boxes is one code, and so is what goes into a field for three to eight digits, but not how many of something they want. Both are also found when the page packs them as base64 or puts spaces between the digits. What a site or the bot filled in is shown, and of a text they added to, their part is covered. Only a real mouse and real keys count as theirs, and the bot's own are known by the time they took. When the person does something in the window while a card waits, the held requests are dropped, the card ends with "You did something in the window meanwhile. The bot looks again.", and a yes that comes later sends nothing.
11. **When BotDesk ends, so does the browser.** Chrome sends what it held when the app that held it is gone. A small program beside it ends that Chrome, and only that one (by its process id and when it started), if the app is killed or crashes.
12. **The picture is private.** It's kept with its approval, given only to whoever may decide it, and deleted with it.
13. **The browser's folder is closed to agents.** A question to read or change what's in `bots-browsers` is a no that nobody is asked about, and Claude Code is told to keep out of it even where it doesn't ask.
14. **What Chrome sends itself is switched off,** because it goes past everything that could hold it. We let a page try each of these while all it sent was refused (Chrome 159), and these arrived: Background Fetch, reports of errors (Reporting, which carry any address a page makes up), pages fetched ahead (speculation rules), and the lookups of FedCM and of payment apps. They're off now, and so are `fetchLater`, periodic sync, network error logging, digital credentials and private state tokens. Held like any request, and left on: beacons, `keepalive`, a worker's background sync, and the older reports of a content security policy.

The server knows six new kinds (`site-open`, `site-read`, `site-type`, `site-final`, `site-send`, `site-save`) under a new name (`browserHolds`). The old ones (`browse…`) are always refused, so an app from before this can't use its browser with a new server.

**Full access never asks,** as everywhere ([ADR 0030](0030-full-access-security-level.md)): choosing it is a yes to everything in advance, and that includes what pages send. So there the bot's next press also sends what someone said no to before; at every other level that asks again.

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

## What the fourth review found

The fourth review (2026-12-26) tried it in a real Chrome. About 25 other ways out held, and an app that was killed sent nothing. These ten didn't. They're fixed, each with a page in the tests that did it. A fifth review looked again on the same day: seven hold, two only partly and one with a limit (below).

| Found | Now |
| --- | --- |
| A page passed itself off as the person with `execCommand('insertText')` | Point 10: only a real mouse and real keys |
| A tab that closes sent: a beacon from `pagehide`, `fetchLater` | Points 8 and 14 |
| A no didn't last: the refused one went from a new tab, and a press in one tab through another | Points 7 and 9: a site holds as a whole |
| Background Fetch wasn't held | Point 14, and what we found beside it |
| Ordered twice, by the person in the window and by a later yes. A click right after scrolling was taken for the bot's | Point 10 |
| A card hid recipients, totals and what came after a long text, and called the bot's mail the person's | Point 2 |
| One yes, two orders | Point 4 |
| "Ping" was too wide | Point 1 |
| Words a person typed got out in an address and in the page's own `confirm` | Covered there too, also as an address writes them |
| The quotes in a title could be imitated | Whatever looks like a quote, in any script, is taken out |

## What the fifth review found

In 0.5.0, on the same day. Fixed for 0.5.1, each with the page that did it, in a real Chrome.

| Found | Now |
| --- | --- |
| A yes to something else on the site made the browser forget a no: "delete number 7" went the next time the page was opened | Point 9: the no belongs to the request, not to the site |
| After a no, the person's click on "Settings" sent it, and so did a page that counts its tries | Point 9: the app asks, outside the page |
| The bot's press went out through a tab the person had opened, when the page passed it on | Point 7: their tabs on that site hold, too. What they really press there goes |
| What a press saved for later went at the next opening | Point 9: such a site holds from the start |
| One harmless press on a page that sends something all the time brought five cards, and the site opened empty for 30 days | Point 8 |
| A code in six boxes and a PIN of four digits reached the model; a PIN as base64 stood on the card | Point 10 |

## Which apps get it

An app from 0.5.1 on (`BROWSER_SINCE` in `desktop_service.py`). **0.5.0 never gets the browser,** whatever is switched on: it can hold what a page sends, but not all of what follows. The server compares the version the app reports, at every step. One it can't read counts as too old, and so do try-out versions (`0.5.1-beta.1`). The agent there isn't offered the browser, and the bot's settings say which computer's BotDesk has to be updated first.

## What stays open

- **What a page only writes down is found when something says so.** A press with final words that sends nothing, or a tab that sends as it closes, makes the site hold the next time. An ordinary press ("Next") that keeps something for later and sends nothing doesn't, and that goes at the next opening.
- **Some pages still open empty or ask often:** one whose regular message begins only after the bot's first press, or has something in it that changes and is no time or counter. We left that strict, because a hole would be open otherwise.
- **The question over the window hasn't been seen on a real screen yet,** only its words and what follows each answer. A page could also bait a person into clicking fast on the spot where "Send it" then appears; the question has no pause against that.
- **The app can't tell a reload with the browser's own button from one by the page.** In a tab of the person's, what such a page sends while the bot works there is refused. An address they typed or a link they pressed loads.
- **A code that the page changes** (reversed, encrypted, a letter for a digit) isn't found.
- **A GET that changes something.** Such a site breaks the web's rules, but there are some. An address that sounds like it waits; that's a guess by words, the only one left that can miss something.
- **A page that acts with a POST or a message just because it was opened,** on a site the bot hasn't used yet. Point 7 lets it. Opening an address that sounds final asks first.
- **Counting firms and consent services on the lists** get what a page sends them.
- **What can't be read is only named.** Some sites pack all they send. The picture and the button are all a person has then, and "always" isn't offered.
- **A card shows what is sent, not what the site makes of it.** `id: 1041` may be another invoice than the person thinks. The picture and the words around the button help.
- **After the person pressed something themself,** that tab may send until the bot's next step, but for what was refused before.
- **In a tab the person opened themself** nothing is held while the bot does nothing on that site, but for what was refused before. What they do in it while a card waits doesn't end that card.
- **While the person has a tab, its page can write into a field as if they did** (`execCommand`), and a later card covers those words as theirs. Who gets it, how much and what it is are shown all the same.
- **Within three seconds of the bot's press** what the page sends counts as the bot's, so the person's own click just then may be refused.
- **Who, how much and what** are found by the names of the fields. A site that calls them something else has them further down on the card.
- **A new way to send in a later Chrome** goes past us until somebody finds it. The list in point 14 is to be gone through again with each big version, and other browsers built on Chromium weren't tried.
- **A site's shared worker** can't tell which tab asked it. While the bot works, what it sends counts as the bot's.
- **Other ways out than requests and WebSockets** (WebTransport, WebRTC data) are taken from pages. A site that needs them doesn't work there.
- **A page that notices** that its line is watched can refuse to work.
- **Only the app's own browser is held.** What an agent does with a command, or with a browser it starts itself, asks as a command does.
- **On Codex and others an agent's reading isn't always asked about,** so for them point 13 only holds where they ask. A program the person runs could read the folder, as with their own Chrome's.
- **Not tried yet:** real sites, a person's real mouse beside the bot, a computer that sleeps while a card waits, Claude Code with the browser's folder closed to it, and macOS. The network going while a card waits was: the bot hears that nothing was sent.
