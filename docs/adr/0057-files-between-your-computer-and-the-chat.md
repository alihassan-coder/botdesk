# ADR 0057: Files between your computer and the chat

Status: accepted, 2026-12-25; built the same day. Builds on [ADR 0036](0036-local-agents-use-botdesks-tools.md) (a local agent uses BotDesk's tools), [ADR 0042](0042-a-local-agent-that-read-the-computer-asks-before-the-web.md) and [ADR 0053](0053-bots-make-real-files.md) (files under a reply).

## Context

A bot that works in someone's own Claude Code or Codex can make almost anything: a workbook, a picture, a zip with a website. But the file stayed in a folder on that computer. The reply said "I saved it in `BotDesk/coder/out`", which helps nobody on a phone, and nobody else in the chat at all. The other way was closed too: someone attached a photo or a scanned PDF, and the agent could only get its text, although these tools can open the file itself.

## Decision

**The agent gets two more tools. The app on the computer does one half of each, the server the other.**

| Tool | What it does |
| --- | --- |
| `files.send` | Reads one file from the bot's working folder and saves it in the bot's Files. It shows as a card under the reply |
| `files.fetch` | Copies a file of the bot's, or a shared one, into `from-botdesk/` in the working folder |

1. **On the server each is an ordinary tool call**: recorded, decided by the policy (`write-internal` and `read`, so they don't ask), read back, and `files.send` can be undone. The bytes travel next to the call (`plugins.files.carrying`), as what a tool is given and answers is recorded and read by models.
2. **What leaves the computer is decided there, in the app's own code**, before anything is sent:
   - only a file inside the bot's working folder, judged by where a link leads;
   - never one whose name says it holds keys or passwords (`.env`, `*.pem`, `id_ed25519`, `client_secret.json`, anything in `.ssh`, and their copies), or an AI tool's settings. The name it was asked for counts, and the one a link leads to;
   - never one with a private key or this computer's own BotDesk key in it;
   - one file at a time, as big as the organization's storage takes.
3. **What comes in never replaces a file**, and never lands outside `from-botdesk/`, not through a link either. A fetched file counts as outside text, like any file a bot reads: after it, risky actions ask. So does a later turn whose steps name that folder.
4. **Only a bot on a computer has them** (`toolset.load(on_a_computer=True)`). They come apart from the other tools (`fileTools`), so an older app never offers what it can't do.

## Why it doesn't ask

The agent's reply already goes to the same people, and it can hold anything the agent has read. A file adds size, not reach. What does reach further, an email with that file, asks as before (ADR 0042).

## Known limits

- A later turn that opens a copy without naming its folder (`cat */plan.txt`), or one the agent moved elsewhere, isn't known to read outside text.
- The name check catches files that are secrets by name. An agent that sets out to pass one on can still copy its text into a file of another name, or into its reply. Copying is a command or an edit, which asks at every level below Autonomous.
- On Vercel a request may have 4.5 MB, whatever the organization's own storage takes. The agent is told the file is too big.
- Folders have to be zipped first.
