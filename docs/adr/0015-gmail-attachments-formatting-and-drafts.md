# 0015: Gmail reads attachments, sends formatted mail and sends saved drafts

- Status: accepted (owner approved the Gmail extras on 2026-11-17)
- Date: 2026-11-17
- Changes: [ADR 0011](0011-gmail-plugin.md) §3, which listed attachments and HTML compose as "not in v1" and said send cards show the full body

## Context

The owner asked for the Gmail extras: read attachments, send formatted mail, and send a draft that's already in the mailbox. Each one widens what a bot can read or send, so each needs a rule that keeps the approval card honest and keeps outside text untrusted.

## Decisions

1. **Attachments are read as text only.** `gmail.read_attachment` returns text-like types (text, HTML converted to text, JSON, CSV, XML), capped and inside an `<email>` block. It is `read` risk with untrusted output, so it taints the run. PDFs, images and Office files are refused with a reason, not downloaded. An attachment is named by its MIME part, because Gmail's attachment ids change between reads.
2. **Formatted mail comes from Markdown we convert, never from HTML the model writes.** `gmail.send` and `gmail.create_draft` take `format: "markdown"` and send `multipart/alternative`: the text as written, plus HTML that BotDesk generates. The model's own HTML is escaped, only `http(s)` and `mailto` links become links, and `format: "html"` is refused. Plain text stays the default.
3. **Sending a saved draft is checked at send time.** An approval card can only show a call's arguments, so `gmail.send_draft` carries the draft's recipients and subject, and the card shows them. Right before sending, the tool fetches the draft and sends it **only if To, Cc, Bcc and Subject still match exactly**. If they don't, nothing is sent. The card doesn't show the draft's body; the person can open the draft in Gmail.
4. **Listing drafts taints the run**, because reply drafts quote outside mail.

## Trade-offs

- The `send_draft` card is less complete than the `send` card (no body). The exact-match check keeps a draft edited after approval from going out.
- Reading an attachment costs one extra request to find its current id.
- Outgoing attachments and reading PDF text are still not supported.

## Update 2026-11-18: the `send_draft` card shows the text

§3 left the body off the card, so a person approved a send without seeing what it says. Now `gmail.list_drafts` returns each draft's whole text (the plain-text part, or the HTML as text, quoted mail included) and its attachments' names, and `gmail.send_draft` carries both, so the card shows them like a `send` card does. At send time the draft must also have the same text (line breaks and spacing aside) and the same attachment names, or nothing is sent. A draft too long to show on a card (over 20 000 characters) can't be sent by a bot. The trade-off above no longer holds: the card shows what is sent. When a draft has both plain text and HTML the card shows the plain text, so the HTML must say the same words in the same order and hide nothing; a draft with another kind of part (a calendar invite) or with characters that don't show isn't sent by a bot either.

## Update 2026-12-26: what else a draft can hold

A review found drafts that passed as the one on the card and weren't. BotDesk didn't write them: a person did, or another program. Such a draft isn't sent, from the web app or anywhere else, and the bot is told what differs from the card:

- its From, Sender, Reply-To or the address for receipts is another one than the connected account's (a second address you send as counts as another one too: the card names only the account);
- its HTML loads something when the mail is opened (a picture from the internet, also from a style), or has a picture written into it. A picture that came along as an attachment is fine: the card names it;
- one of its links leads to an address that doesn't stand in the text on the card, whole;
- it has something only some mail programs show (`<noscript>`, a part for Outlook, words in a style or in place of a picture, a form).

The person can still send it from Gmail. `gmail.list_drafts` says the same of such a draft beforehand, so a bot needn't ask for a yes that leads nowhere. And `gmail.send_draft` can't be approved from Slack any more ([ADR 0063](0063-talk-to-bots-from-slack.md)).
