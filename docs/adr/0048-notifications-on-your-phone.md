# ADR 0048: BotDesk on your phone, with Web Push and no app store

Status: accepted, 2026-12-23. Adds to [ADR 0031](0031-desktop-app.md) (the desktop app tells you by itself) and the approval reminders (email).

## Context

Bots stop and wait for a yes, and the person who can say it is often not at a computer. A phone app in two stores costs money, a review for each release and a build pipeline, and every self-hoster would need their own. Phones can do this from the web: a web app on the home screen, and Web Push (iOS 16.4 and newer, Android, and every desktop browser).

## Decision

- **An installable web app.** A manifest with our icons; a page of its own from the home screen. On an iPhone notifications work only from there, so Settings → Notifications draws the two steps.
- **A service worker for notifications only** (`public/sw.js`): it shows one and opens its page. It has no `fetch` handler, so it can't serve an old app after a deploy, and nothing works offline: a stale approval is worse than none. It's registered when someone switches notifications on, and removed when they switch them off. Never in the desktop app or the demo.
- **Nothing to set up.** The server makes its own VAPID key the first time and keeps it sealed with `SECRET_KEY`, like other secrets. With a new `SECRET_KEY` it makes a new one; browsers switch themselves on again the next time BotDesk opens.
- **A device belongs to its sign-in** (`push_subscriptions.session_id`, deleted with the session). Signing out, a new password or an expired session ends its notifications without anything else to remember. At most 10 devices a person.
- **What's told, each at most once a person:** an approval, to exactly the people who can decide it (the same rule as the reminder email, `approval_service.who_decides`); a routine or a job of 3 minutes or more that finished; a bot that needs a check, failed, or stopped at its limit. Routines and failing bots at most once an hour. A run that goes on after Try again or Continue is news again when it ends; one that gets stuck on another call, too. Three switches: approvals, finished, stuck.
- **Quiet while you're here.** A browser with BotDesk open and in use says so every 30 seconds (`sessions.looked_at`); within 75 seconds of that nothing buzzes, on any device. An approval is looked at again a minute and a half later, until you left or someone decided; a finished or failed job once (you may just have closed the laptop). Whether it's still true is checked again right before sending. The same question decides what counts as read (`lib/in-use.ts`): a reply that arrives in a chat left open on a desk is unread until you're back, or your phone would think you saw it.
- **A lock screen is public.** It shows the bot's name, the kind of action in our own words (a built-in tool's title, "Use one of your connected apps", "Do something on your computer"), the group and, for people in several, the organization. Never a message, an argument, an error, or a name an outside server or a local agent chose.
- **You say yes in BotDesk, not on the lock screen.** The notification has no buttons. It opens `/approvals/<id>`, which shows exactly what the bot wants to do, or says who already decided.
- **The push address is hostile input.** It comes from a browser: https on port 443 only, public addresses only through the URL guard (even where a self-hoster allows private model servers), no redirects, 8 seconds at most, the answer's body never read, and what it answered never shown. A person's devices are sent to one at a time, so slow addresses take one place of a worker and not all. The address is a secret: anyone who has it can send there, so it's in no log (httpx's own request lines are off).

## Why our own encryption

`pywebpush` is MPL-2.0, which our licence rule doesn't allow. `webpush` on PyPI is MIT, but it's one person's small package, takes no salt or key from outside (so it can't be checked against the RFC's example), and would save about 60 lines. `src/core/web_push.py` does RFC 8291 and 8292 with `cryptography`, which we already have, and is tested against the examples printed in both.

## Why not

- **Firebase, OneSignal or another relay.** An account and a key for every self-hoster, and a company in between. The browsers' own push services (Google, Apple, Mozilla) are in between anyway, and can't read what's in a message.
- **Approve from the notification.** Whoever picks up the phone could, without seeing what it does.
- **An offline copy of the app.** See the service worker above.
- **Telling everyone in the chat.** Two people deciding the same thing, or a buzz nobody can act on.

## Consequences

- The server must reach the internet for this, and be served over https (browsers require it; `localhost` counts).
- An iPhone keeps the home screen's app apart from Safari: people sign in there once more.
- Google's, Apple's and Mozilla's push services see when, and to which device, a notification goes.
- Migration `7d1e5c9a3b60`: `push_keys`, `push_subscriptions`, `push_notices`, `push_settings` and the nullable `sessions.looked_at`.
- Later, if phones need more than this (widgets, sharing a file to a bot), an Expo app can use the same API.
