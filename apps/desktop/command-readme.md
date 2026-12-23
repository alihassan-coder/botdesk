# botdesk

Your [BotDesk](https://github.com/alihassan-coder/botdesk) bots at work on a computer of your own that's always on: a mini PC, an old laptop, a home server. They work with the Claude Code, Codex or other AI tool you signed in to there, on the plan you already have, while your own laptop is closed.

You need Node.js 22 or newer on that computer, and one of the tools, signed in.

1. In BotDesk, open **Settings → Local agents → Add a computer that's always on**.
2. Run the command it shows on that computer.

| Command | |
|---|---|
| `botdesk link <code>` | Links this computer, checks its tools, says which are ready |
| `botdesk start` | Works day and night: a systemd user service on Linux, a launch agent on macOS |
| `botdesk stop` | Stops, until you start it again |
| `botdesk run` | Works only while the window is open |
| `botdesk status` | Linked, connected, and which tools are ready |
| `botdesk unlink` | Ends the link, here and in BotDesk |

What a bot may do is decided in BotDesk, as always: it asks for your approval there before risky actions.

This computer's link is in `~/.config/botdesk`, in a file only you can read. Unlinking the computer in BotDesk ends it.

More: [Bots that work while your laptop is closed](https://github.com/alihassan-coder/botdesk/blob/main/docs/always-on-computer.md)
