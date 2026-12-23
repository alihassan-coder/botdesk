# Bots that work while your laptop is closed

A bot can work on your own AI plan: Claude Code, Codex, OpenCode or another tool you signed in to on your computer. With the desktop app that works while that computer is on. If you have a computer that's always on (a mini PC, a home server, an old laptop in a drawer), link it once, and your bots work there day and night. It needs no screen.

It works for you alone: your plan is only ever used for what you ask. Use **a computer of your own**, not a server you share or rent out to a team. The makers of these tools let you run them yourself; they don't let a service do it for others.

## What you need

- A computer of your own with Linux or macOS that never goes to sleep. On Windows, use the [desktop app](https://botdesk-team.vercel.app/downloads): it starts when you sign in and stays in the tray.
- [Node.js](https://nodejs.org) 22 or newer on it.
- Claude Code, Codex, OpenCode, Antigravity or Copilot CLI on it, signed in as you. Start the tool once in a terminal there to sign in.

## Link it

1. In BotDesk, in any browser: **Settings → Local agents → Add a computer that's always on**.
2. Copy the command and run it on that computer, in a terminal or over SSH. The code in it works once, for 10 minutes.
3. The page shows the computer as soon as it's linked, with the tools that are ready there.

That's all. Give a bot one of those tools as its model ("On your computer" in the model picker), and it works there. It asks you in BotDesk before anything risky, exactly as with the desktop app: on your phone, in the browser, wherever you are.

**With more than one computer,** a chat stays on the computer where that bot last worked for you in it, as long as that's online: its files and the tool's memory of the chat are there. A new chat goes to a computer that's always on first. Work that nobody has begun moves too: close the laptop, and the other computer picks it up.

## What it says and does

| Command | |
|---|---|
| `botdesk status` | Linked, connected, and which tools are ready or still need you to sign in |
| `botdesk start` | Works day and night, and starts again by itself. The command from the page does this for you (`--start`) |
| `botdesk stop` | Stops, until you start it again. What a bot hasn't finished goes on then |
| `botdesk run` | Works only while the window is open. Ctrl+C ends it |
| `botdesk unlink` | Ends the link, here and in BotDesk |
| `botdesk link <code>` | Links this computer. `--name` gives it a name, `--server` is for a BotDesk of your own |

- **Linux:** `start` makes a systemd service for your user, and keeps it on after you sign out. Some systems want that allowed once by an administrator; then it says which command to run. A Linux without systemd: keep `botdesk run` going with what your system has. `nohup` isn't enough: it ends with its terminal.
- **macOS:** `start` works while you're signed in on the Mac, and begins when you sign in. On a Mac nobody sits at, turn on automatic login (System Settings → Users & Groups).
- **"command not found: botdesk"**: `~/.local/bin` isn't on your terminal's path. Linking prints the full name to use.

## Where things are

| | |
|---|---|
| Your bots' files | `~/BotDesk`, a folder for each bot |
| This computer's link | `~/.config/botdesk/botdesk-link.json`, a file only you can read. It isn't encrypted: on a computer without a screen there's nothing to keep a key in. It opens only this computer's work in BotDesk, not your account |
| The program | `~/.local/share/botdesk`, started by `~/.local/bin/botdesk` |
| What it said | Linux: `journalctl --user -u botdesk`. macOS: `~/Library/Logs/botdesk.log`. It never holds what a chat is about |

Lost the computer, or sold it? **Settings → Local agents → Unlink** ends its link at once, from anywhere.

## A new version

It never updates itself. When there's a newer one, `botdesk status` says so and shows the one command that gets it.

## If it doesn't work

Run `botdesk status` on that computer; it says what's missing.

- **"Not running"**: `botdesk start`.
- **"Can't reach the server"**: the computer's network, or a proxy. `HTTPS_PROXY` and `NODE_USE_ENV_PROXY=1` from your terminal are kept when you run `botdesk start`.
- **A tool is "not signed in"**: start it there and sign in. BotDesk looks again every 10 minutes.
- **A tool works in your terminal, but not here**: a sign-in through an environment variable, such as `ANTHROPIC_API_KEY`, isn't passed on to the service. Sign in inside the tool instead.
- **"Run this without sudo"**: BotDesk works for the person who runs it, with their files and their tools' sign-ins. Paste the same command without `sudo`; the code in it still works.
- **npm says `EALLOWREMOTE`**: copy the whole command; `--allow-remote=all` belongs to it. Newer versions of npm start a program from an address only with that.

Why it's built this way: [ADR 0052](adr/0052-bots-that-work-while-your-laptop-is-closed.md).
