# 0027: Webhook triggers: any app can start a bot's task

- Status: accepted (owner asked for event triggers on 2026-12-01: "implement all … points"; the design is mine)
- Date: 2026-12-01
- Based on: [ADR 0011](0011-gmail-and-triggers.md) (triggers: an event becomes a message and a tainted run), [ADR 0004](0004-agent-runtime-and-safety.md) (taint, approvals)

## Context

Bots react to new email (the Gmail trigger, polled every minute). Teams want bots to react to everything else too: a payment in Stripe, a form filled in, a deploy that failed, a row added by Zapier or n8n. Almost every app can call a URL when something happens (a webhook); few can be polled.

## Decision

1. **A webhook belongs to one bot.** Owners and admins add it in the bot's Tools tab: a name ("Stripe payments") and what to do with each event ("Thank the customer by email and log the payment"). BotDesk shows its URL once: `POST {API_PUBLIC_URL}/api/v1/hooks/{secret}`. The secret is 32 random bytes; only its SHA-256 is kept, with its last 4 characters to tell webhooks apart. Lost: make a new URL (the old one stops working).
2. **An event works like a Gmail trigger's.** In the bot's DM with whoever added the webhook, a system message ("Stripe payments received an event") with a `trigger-event` part, and a queued run that acts for that person (their keys and accounts, their budget rules) and **starts tainted**: the body came from outside, so anything that sends something out still asks (ADR 0004). The model reads the body inside `<untrusted-content>`, and the webhook's own instructions (written by an owner or admin) outside it.
3. **The door stays narrow.** Anyone with the URL can post, so: a body of at most 64 KB (JSON, or text), at most 30 events a minute per webhook (429 after), and an unknown, removed or paused webhook answers 404 with nothing more. No cookies, no other route: the URL is the credential. An event is answered 202 as soon as its message and run are saved; the run does its work after.
4. **Switch off, rename, change the instructions or remove it** any time (owners and admins); the list (without secrets) is visible to everyone in the organization, with when it last received an event and how many.

## Considered options

- **Signed webhooks (HMAC per provider):** each app signs differently (Stripe, GitHub, Shopify…). The secret URL works with every app today; per-provider signature checks can be added to a webhook later.
- **A shared inbox URL per organization, routed by a field:** one leaked URL would reach every bot, and routing on a field the sender controls is fragile.

## Consequences

- A leaked URL lets someone start tasks (costing the organization's AI budget) until it is replaced. The rate limit and budgets cap the damage; the taint means it can never make a bot send something out without a person's OK.
- Locally, outside apps can't reach `localhost`: test with `curl`, or a tunnel.
- The URL is a secret, so it never reaches BotDesk's access log (`/api/v1/hooks/<redacted>`); mask that path in a proxy's logs too. One address may call webhooks 120 times a minute (any webhook, or none), before any lookup.
- A webhook keeps working while whoever added it is in the organization, even if they are no longer an owner or admin; removing them from the organization stops it.
