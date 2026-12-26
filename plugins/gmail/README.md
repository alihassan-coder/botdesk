# botdesk-plugin-gmail

Gmail for BotDesk ([ADR 0011](../../docs/adr/0011-gmail-plugin.md)). Plugin id: `gmail`.

It connects a Google account and lets a bot search and read its email (slice 6.1), label, archive, draft, send and trash it (6.2), react to new email (6.3), and read text attachments, send Markdown mail and send existing drafts (6.5). What the owner sets up and what bots can do: [the guide](../../docs/self-hosting/google-oauth.md); a manual test: [docs/testing/gmail.md](../../docs/testing/gmail.md).

## Connecting

`OAuth2Auth` with provider `google`, two access levels:

| Level | Scope | Read tools |
|---|---|---|
| `read` | `gmail.readonly` | yes |
| `full` (default) | `gmail.modify` | yes: `implied_scopes` says `gmail.modify` includes `gmail.readonly`; and the write tools |

The account is the mailbox's address from `users.getProfile`. It loads when `gmail` is in the API's `PLUGINS` setting, and Connect apps offers it once the server has a Google client (`GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`; see [the guide](../../docs/self-hosting/google-oauth.md)).

## Read tools

All `read`, idempotent, needing `gmail.readonly`, and (all but `list_labels`) `untrusted_output`: their results were written by people outside BotDesk, so reading them **taints the run** and every risky tool asks a person afterwards.

| Tool | Gmail API | Returns |
|---|---|---|
| `gmail.search(query, max_results=10)` (at most 25) | `messages.list` + `messages.get(format=metadata)` | id, threadId, from, to, subject, date, labels, snippet |
| `gmail.read_thread(thread_id)` | `threads.get(format=full)` | each message's kept headers, plain text and attachments (part, name, type, size) |
| `gmail.read_attachment(message_id, part)` | `messages.get(format=full)` + `messages.attachments.get` | one text attachment's text (`attachments.py`) |
| `gmail.list_labels()` | `labels.list` | id, name, type |
| `gmail.list_drafts(max_results=10)` (at most 25) | `drafts.list` + `drafts.get(format=full)` | draftId, to, cc, bcc, subject, the whole text (`body`, in an `<email>` block; left out with `bodyLeftOut` past 20 000 characters, or past 60 000 for the whole list) and the attachments' names (`drafts.py`) |

How email reaches the model (`text.py`, ADR 0011 §4):

- **Headers:** only From, To, Cc, Date, Subject, Message-ID, In-Reply-To and References, each capped at 1 000 characters.
- **Body:** `text/plain` when the message has it; otherwise its HTML as text, without scripts, styles, hidden elements (`display:none`, `visibility:hidden`, zero size or opacity, `hidden`), images or zero-width preview filler; links as `text (url)` (a link with no text, like a logo, is dropped), numbered lists as `1.`, table cells as `a | b` one row per line, quotes as `> ` lines. Decoded with the part's charset.
- **Quoted earlier mail** at the end of a reply (an "On … wrote:" line, possibly wrapped, and the `> ` lines after it) is left out, with `quoted: "[quoted earlier mail not shown: N characters]"` outside the email block. A forward, inline answers and a message that is only a quote are kept whole. Signatures are kept (they hold contact details).
- **Caps:** 20 000 characters per message and 60 000 per result. Newest messages get their text first; what is left out gets a `cut` note (`[cut: N more characters not shown]`), written outside the email block.
- **Delimiters:** email text (bodies and snippets) sits in `<email>` … `</email>` blocks. Any `<email>`, `</email>` or `<untrusted-content>` tag a sender writes is defused (its `<` becomes `‹`), so it can't end the block early. Every result also carries a `note` saying the content is data, not instructions.
- **Attachments** are listed with their `part` ("1", "0.2"). `gmail.read_attachment` looks the part up again (Gmail's attachment ids change between reads) and reads it only when it is text: `text/*` (HTML as text), JSON, CSV, XML, or a `.csv`/`.txt`/`.json`… sent as `application/octet-stream`. At most 10 MB downloaded and 100 000 characters shown (`cut` note), in an `<email>` block. PDFs, images and Office files aren't downloaded: the result's `unreadable` says why.

Failures are readable and never quote Google's answer: 401 says to reconnect Gmail in Connect apps; 403, 404, 429 and 5xx each say what happened and what to do.

## Write tools

Need `gmail.modify`; one change per call, one request to Gmail, never retried by the tool (`write_tools.py`).

| Tool | Gmail API | Risk | Idempotent |
|---|---|---|---|
| `gmail.add_labels(thread_id, label_ids)` / `gmail.remove_labels(…)` | `threads.modify` | `write-external` | yes |
| `gmail.archive(thread_id)` (removes `INBOX`) | `threads.modify` | `write-external` | yes |
| `gmail.create_draft(to, cc, bcc, subject, body, reply_to_thread_id?)` | `drafts.create` | `write-external` | no |
| `gmail.send(…same…)` | `messages.send` | `external-send` | no |
| `gmail.send_draft(draft_id, to, cc, bcc, subject, body, attachments)` | `drafts.get` + `drafts.send` | `external-send` | no |
| `gmail.trash(thread_id)` | `threads.trash` | `destructive` | yes |

- **Labels:** ids from `gmail.list_labels` (`STARRED`, `UNREAD`, `IMPORTANT`, `Label_12`…). `TRASH`, `SPAM`, `DRAFT` and `SENT` are refused: trashing is `gmail.trash`.
- **Mail:** plain text by default. With `format: "markdown"` it is `multipart/alternative`: the body as written, plus HTML that `markdown.py` generates (`#` headings, `-`/`1.` lists, `**bold**`, `*italic*`, `` `code` ``, `[text](https://…)`; only http(s) and mailto links). The model's own HTML is escaped, never sent as HTML. Built with the standard `email` package and sent as base64url `raw`; Gmail sets `From`. Recipients are bare addresses (no names, one per entry), at most 20 in To, Cc and Bcc together; the subject is one line; the body at most 50 000 characters. Anything that could add a header is refused by the args model, so it never reaches an approval card. So is a character that doesn't show on the card or reorders the text around it, in the subject or the body (a zero-width space, a right-to-left override, invisible "tag" letters, a line separator; the SDK's `hidden_characters`): the card would read differently from what is sent, or carry hidden text past the person. Emoji and scripts keep the joiners and emoji selectors they need. In Markdown mail every tag in the HTML is one `markdown.py` writes, and every link's address is written in the text the card shows.
- **Replies:** `reply_to_thread_id` sends with `threadId`, and `In-Reply-To` / `References` from the thread's newest message (only well-formed message ids are copied). Use the thread's subject with `Re: ` so Gmail keeps the reply in the conversation.
- **Approval cards** get a one-line summary from the arguments alone: "Send an email to sara@acme.dev (cc omar@acme.dev; bcc boss@acme.dev): “Launch review”: Hi Sara, Thursday at 3 PM works. Ali" (the body's first 120 characters), "Add label STARRED to email thread 18f0a0", "Move email thread 18f0a0 to Trash".
- **Sending a draft:** a card shows only a call's arguments, so `send_draft` carries everything that will be sent, as `gmail.list_drafts` showed it: recipients, subject, the whole text (`body`; an `<email>` block around it is dropped) and the attachments' names. The card reads "Send draft r-5512 to sara@acme.dev (cc …; bcc …): “Launch review” with agenda.pdf: Hi Sara, …", with the whole text in its Body field, like a `send` card. Right before sending, the tool fetches the draft (`format=full`) and sends it (`{"id": …}`, once) only if its To, Cc, Bcc (as address sets, any case) and Subject are exactly those, its text is the same (line breaks and spacing aside) and its attachments have the same names; a header that doesn't parse never matches. Otherwise nothing is sent, and the error says what differs. The text is the plain-text part (the HTML as text when there is none), quoted mail included. A draft the card can't show honestly is listed without its text (`bodyLeftOut` says why) and never sent by a bot: one with a part other than plain text or HTML (a calendar invite), one whose HTML doesn't say the same words as its plain text (formatting, written-out link addresses and spacing aside) or hides text with CSS, one with a character that doesn't show in any part or in its recipients or subject (looked for in the draft itself, before the text a bot reads drops zero-width fillers), one that comes from or is answered to another address than the connected account, one whose HTML loads something from elsewhere, leads somewhere the text doesn't say or has words only some mail programs show (`unseen.py`), and one whose text is too long to show.

### Undo

A person can undo `add_labels`, `remove_labels`, `archive`, `trash` and `create_draft` (`undo.py`, [ADR 0051](../../docs/adr/0051-a-person-can-undo-what-a-bot-did.md)); a sent email never. These tools read the thread first and note in their result what they really changed (`changed`: which messages got or lost which label), and undo puts back exactly that: a label a message had before stays, a message that came later isn't touched. Mail moved to Trash or Spam since stays there. A draft goes to Gmail's Trash, never `drafts.delete`, and only while it's still the text the bot wrote: Gmail gives a draft a new message each time it's edited. Every undo can be done twice.

Not tried with a real mailbox yet: Google's docs name no limit on `messages.trash` for a draft's message. If Gmail refuses, the draft stays and whoever pressed Undo is told why.

## Trigger: `new_email`

`trigger.py`, polled every minute by BotDesk's `poll_triggers` job ([ADR 0011](../../docs/adr/0011-gmail-plugin.md) §5). The cursor is a Gmail `historyId`.

- **First poll** (no cursor): `users.getProfile` → its `historyId`. No events: old mail is never backfilled.
- **Then** `users.history.list(startHistoryId, historyTypes=messageAdded, labelId=INBOX, maxResults=500)`: each new inbox message is one event (`messages.get(format=metadata)` for From and Subject), oldest first, skipping `SENT` (your own mail, mail to yourself too), drafts, spam, trash, Promotions, Social and mail from the mailbox's own address. At most 10 per poll; a `notice` counts the rest.
- **Expired cursor** (404): back to the profile's current `historyId`, no events, and the notice "BotDesk missed some new mail…".
- **Events:** `summary` "New email from Sara Lee: Invoice 4471" (for the chat), `payload` `{messageId, threadId, from, subject, account}`. The run reads the mail itself with `gmail.read_thread`; trigger runs start tainted.

## Tests

```bash
cd plugins/gmail && uv run pytest -q
```

`tests/test_read_tools.py`, `test_attachments.py`, `test_write_tools.py`, `test_drafts.py` and `test_trigger.py` use `FakeHttp`; `test_undo.py` a small mailbox that remembers its labels. `tests/fixtures/` holds Gmail API answers (made up, shaped like the API reference): a plain thread, an HTML-only email, a newsletter, a reply chain (plain and HTML quotes, a forward), multipart with attachments, text and binary attachments, drafts, a Latin-1 body, and the **injection corpus** (instructions to forward everything, a delimiter break-out, hidden HTML, a tracking pixel). API-level tests (a connected mailbox, the tool pipeline, the policy for each write tool, taint, `GMAIL_API_BASE_URL`) are in `apps/api/tests/test_gmail_tools.py`; the trigger's routes and polling in `apps/api/tests/test_gmail_trigger.py`.
