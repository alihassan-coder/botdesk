# ADR 0052: Bots that work while your laptop is closed

Status: accepted, 2026-12-23; built the same day, with [some things settled while building](#settled-while-building). For people: [Bots that work while your laptop is closed](../always-on-computer.md). Builds on [ADR 0033](0033-local-agents-on-the-desktop.md) (local agents), [ADR 0036](0036-local-agents-use-botdesks-tools.md) (their BotDesk tools), [ADR 0040](0040-local-turns-wait-and-resume.md) (turns wait and carry on) and [ADR 0042](0042-a-local-agent-that-read-the-computer-asks-before-the-web.md). Changes ADR 0033 decision 2: the desktop app is no longer the only program that runs local agents.

## Context

BotDesk's promise is that the AI plan you already pay for becomes a team that finishes work while you're away. On a plan, that is only true while your computer is on and the desktop app is open. A morning routine on a closed laptop waits until you open it, or falls back to a paid key.

Many people have a computer that never sleeps: an old laptop, a mini PC, a home server. It often has no screen, so an app with a window doesn't fit.

The part of the desktop app that runs local agents (`apps/desktop/src/local-agents`) has one file that touches Electron. The rest is Node.

## Decision

**The same code runs without a window, as a command: `botdesk`. A computer linked that way is a Desktop like any other.**

### Linking: one command to paste

1. In Settings → Local agents, in any browser: **Add a computer that's always on**. BotDesk makes a **link code** and shows one command with the code in it.
2. The person runs it on the other computer. The command sends the code, and gets the desktop token.
3. The page shows the computer as soon as it's linked.

- A code works once, for 10 minutes, for the person who made it. The server keeps only its hash. Making a new one ends the one before.
- The code goes from the signed-in page to the computer, not the other way round. Sign-ins where a person approves a code they were sent can be abused: someone sends you *their* code, and your bots' chats go to their computer.
- Using a code is the only new thing a caller without a token can do. It's limited per address, and a wrong, used and expired code get the same answer.

### The token is kept in a file

There is no keyring to rely on without a desktop session. The token goes in a file only that user can read, as `gh`, `npm` and `docker` do, and the command says so when it links. The token opens only the desktop's own endpoints (ADR 0033 §7), and Unlink on the website ends it.

### What the command does

| Command | |
|---|---|
| `botdesk link <code>` | Links this computer, checks its tools, says which are ready |
| `botdesk run` | Works until it's stopped. The first Ctrl+C finishes what's being sent and lets the server hand open turns over again (ADR 0040); it doesn't wait for the agent |
| `botdesk start`, `botdesk stop` | Keeps it running after sign-out and restarts: a systemd user service on Linux, a launch agent on macOS |
| `botdesk status` | Linked or not, connected or not, which tools are ready and what's missing |
| `botdesk unlink` | Forgets the link, here and on the server |

- No questions and no window: everything a person decides, they decide in BotDesk.
- On Windows the desktop app starts at sign-in and stays in the tray, so `start` points there.
- Signing in to Claude Code, Codex or OpenCode stays in the tool itself, on that computer. `status` shows the command for it.

### Which computer takes a turn

Today it's the one seen last, so with two computers online a chat would jump between them, and lose the agent's session and files. Now:

1. The computer where this chat's last turn with this tool ran, if it's online.
2. Otherwise an always-on computer that's online, then any other that's online.
3. Otherwise the one seen last, and the turn waits for it.

The server knows which are always on: a Desktop says whether it's the app or the command.

### How it's delivered

One archive with compiled JavaScript and no dependencies, attached to the GitHub release next to the installers, for Node 22 and newer. npm's `npx` can run it from its address, so nothing waits for an npm account. It's built from `apps/desktop`, by the same compiler and tested by the same tests, so there's one copy of the code. It says when a newer version exists, and never updates itself.

## Only on a computer of your own

OpenAI's Codex app server is for local use and not for hosted services, and Anthropic and Google let a person run the unmodified tool they signed in to themselves (ADR 0033, Context). So:

- The page and the docs say "a computer of your own", never "a server for your team".
- One person's plan still serves only that person's runs.
- BotDesk doesn't offer to run this on its own server, or on a bot's cloud computer.

## Considered

- **A device sign-in** (the computer shows a code, the person approves it in the browser). Common and familiar, but open to the abuse above, and it needs a public endpoint that writes rows for anyone.
- **A package shared by the app and the command.** Cleaner on paper, but electron-builder and pnpm workspaces would need their own packing step for the installers that already work. Two entry points in one folder do the same.
- **A Docker image.** The tools, their sign-ins and the bots' files are on the computer, not in a container. Maybe later, for people who ask.
- **Electron without a window.** 200 MB, and it needs a display on Linux.

## Settled while building

- **npm 12 doesn't run a program from an address unless it's told to** (`EALLOWREMOTE`; `allow-remote` is `none` by default). So the command the page shows is `npx -y --allow-remote=all <address> link <code> --start`. Older versions of npm ignore the word.
- **On macOS, `start` lasts as long as the person is signed in**, not after sign-out: a launch agent belongs to a login session, and only a daemon that an administrator installs would outlast it. It starts at every sign-in, and the command and the docs say to turn on automatic login on a Mac nobody sits at. On Linux it does last after sign-out ("lingering"), which some systems let only an administrator turn on; `start` says so then.
- **"The computer where this chat's last turn ran"** means this bot's last turn in this chat, for this person, with this tool: that's whose session and files are there.
- **`unlink` needed a route of its own**, `DELETE /api/v1/desktop`, with the desktop's token.
- **A new or reset password ends an open link code**, as it ends sessions.
- **An agent on that computer can read the token's file**, as it can read that person's other files: some tools look at a file without asking. So the program replaces the token in everything it sends for a turn, and whatever an agent has read, it asks before it opens a web address (ADR 0042). An agent that sets out to pass the token on in another form still could; it does only what that computer may do, and Unlink ends it. The desktop app's token stays encrypted.
- **A bot may not quietly change the program that asks the questions.** A question that names the program, its launcher or what starts it counts as the riskiest kind, so an Autonomous bot asks too. Only Full access, which asks nothing, doesn't.
- **A turn goes to a computer that has its model**, when at least one has. OpenCode's models depend on what's set up on each computer.
- **A turn nobody has begun moves** to another ready computer of the same person once its own is offline: they closed the laptop and wrote from their phone. One that has begun never does, since its session and files are there.
- **The page offers it only once a release holds the command** (from 0.4.0 on).

Known, and left as it is:

- `botdesk run` ends with its terminal, even with `nohup`. A Linux without systemd needs a service manager of its own for it.
- Two `botdesk run` started in the same moment after a crash could both begin to work. `start` never does that.
- A computer that somebody linked with a stolen session survives a password reset, like the desktop app's. The list of computers in Settings shows it.
- When the power goes at the moment a person answers, the server can't tell that nobody heard it, and the agent asks once more. It never does the thing twice.
- Nobody is told when a new computer is linked.

npx also keeps what it once got from an address, so the same command would start the old version for good. That's why "a newer version exists" comes with that release's own address, and why `link` copies the program to a place that lasts.

## What stays the same

Approvals, the security level, taint, receipts, second opinions, ADR 0042's question before the web, waiting for a plan's limit: all of it is on the server and in the shared code. The command adds no way around any of it.
