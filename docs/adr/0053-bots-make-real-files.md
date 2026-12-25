# ADR 0053: Bots make real files

Status: accepted, 2026-12-25. Built, on the server and in the web app. **Nothing in it was tried with a live AI key**: see "Not proven yet". Builds on [ADR 0017](0017-bot-browsers-and-file-storage.md) (Files), [ADR 0038](0038-bots-search-and-read-the-web.md) (which AI company a tool may ask) and [ADR 0051](0051-a-person-can-undo-what-a-bot-did.md) (Undo).

## Context

People ask a bot for a report, a price list or a few slides, and get text to copy. A bot could only save text files, and couldn't read the Word and Excel files people gave it.

The big AI companies let a model run code in a sandbox and hand back files. That needs their key, costs money, takes minutes, and leaves out every bot on Gemini, Groq, OpenRouter or a server of one's own. Yet most files people want are words, tables and a chart: that takes no code at all.

## Decision

**A core plugin, `workshop`, shown as "Make files", on for every bot. One tool for what's only layout, made on our own server; one for what needs code, at a company the organization already chose.**

### `workshop.write`: made here

- Word and PDF from Markdown, Excel from rows, PowerPoint from slides. No code, no other company, nothing to pay, the same on every model.
- The looks are ours, not the model's: neutral greys, one blue, chart colours that people who are colour-blind can tell apart. No BotDesk name in them: the file is the person's.
- Workbooks hold real numbers, dates and formulas. BotDesk works the usual formulas out itself, so a preview on a phone shows results, the bot reads them ("Total: $41,350") and a broken formula comes back to it before the file is made. A formula it can't work out is kept, and the bot is told. Functions that fetch something when a file is opened (`WEBSERVICE`, links to other files) are refused.
- It's forgiving about how a model writes a table (CSV, objects, JSON in text, Markdown), and says how to put the call right when it can't tell.
- **A PDF brings its letters along**, so it can only hold what a font here has: Helvetica for Western Europe, Geist (OFL, bundled) for Polish, Turkish, Vietnamese, Russian and the like. Arabic, Urdu, Hebrew, Chinese or Hindi also need shaping. Rather than a page of empty boxes, the bot is told to make a Word document, where they come out right.

### `workshop.run`: "Work it out with code"

- A task in words, files to work on, names of files wanted back. The company's own model works on it in the company's own sandbox: Anthropic (code execution, with its skills for Office files) or OpenAI (code interpreter, in a container we make).
- **Which company**: as `web.search` does. The bot's own, its backup model's, then another whose key the organization added; never the server's own key when nobody chose that company, and never another company for a bot on a custom server. Its model is the bot's own when it's that company's, else a capable one, not the cheapest: here the quality of the file is the point.
- **Only offered when there's such a key.** `workshop.write` always is.
- The files go to that company, and the tool says so. The sandboxes have no internet, and we never switch it on. What we uploaded and what it made there is deleted right after, also after Stop; uploads expire within the hour if we can't. Anthropic has no call to delete a container and may keep one for 30 days.
- What comes back is outside text: it taints the run.
- Its tokens and the sandbox's price count in the bot's usage and budget, also when it's stopped. Anthropic's first 1,550 hours a month are free, but nothing tells us how many are left, so we count them: rather a cent too much than a budget that's wrong.
- At most 10 minutes. A 401 here never marks a key as wrong: a key limited to chatting works for chatting.
- **Not OpenRouter yet**: its shell is a beta, only works on two of its APIs, and its docs don't say what's installed. Not Gemini (its code gives back only pictures; its managed agent has open internet by default), Groq or xAI (nothing says how files come back).

### What both do

- A file goes into the bot's Files the way `files.save` puts it there: sizes, quota, versions, read back and opened before the receipt says so, and Undo.
- It stands with the bot's reply as a card: Download, Open in Files. From the record of what the tools did, never from what the model says it made.

### Reading

`files.read` (and `web.read`) reads Word, Excel and PowerPoint as text. Such files come from anybody, and a small one can unpack to gigabytes, so we read them with a small reader of our own: no entities, a limit on what's unpacked, on time and on text. Libraries that open them for editing don't promise that.

## Why not

- **Let the model write Python that we run.** Then we'd run strangers' code on our server, or everyone needs a sandbox.
- **Only the companies' sandboxes.** Most bots have none, and a letter shouldn't cost cents and minutes.
- **LibreOffice for conversions.** Hundreds of megabytes and its own security problems, on servers people run themselves.

## Consequences

- New libraries: XlsxWriter, ReportLab, lxml (BSD), python-docx, python-pptx, markdown-it-py (MIT); openpyxl (MIT) only in tests. One font (OFL).
- One migration, data only: the plugin for existing bots.
- `files.save` refuses names that end in .docx, .xlsx, .pptx or .pdf: words saved under such a name don't open.

## Not proven yet

- **No live key was used.** The calls to Anthropic and OpenAI are written from their docs and tested against a stand-in built from those. To try first: Anthropic's Files answers with `anthropic-version: 2023-06-01`, how an expired container is refused, what a restricted OpenAI key gets, and an Excel, Word, PowerPoint and PDF file from each.
- Made files are opened again in tests with other libraries. Nobody has opened them in Microsoft Office, Google or Apple's programs yet; the slides were never seen in a slide program.
- The two requests that work can take minutes without a byte coming back. A proxy in between may cut them off; streaming would help and isn't built.
