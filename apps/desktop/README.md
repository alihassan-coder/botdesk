# @botdesk/desktop

The BotDesk desktop app for Windows, macOS and Linux, built with Electron. It's **a window onto BotDesk at https://botdesk-team.vercel.app**: the window shows the web app, the same screens as in a browser, and the app adds what a browser tab can't:

- **Approval notifications:** when a bot asks for approval, a system notification says who and what. Clicking it opens Approvals. (Not while the BotDesk window is in front: you can see it there already.)
- **The waiting count:** how many approvals wait for you, as a number on the Dock icon (macOS), a dot on the taskbar icon (Windows), and in the tray icon's tooltip.
- **A tray icon:** closing the window keeps BotDesk running in the tray (the menu bar on macOS), so notifications still arrive. Its menu has Open BotDesk, Start at login (off until you turn it on) and Quit BotDesk.
- **Remembered:** your sign-in (one Session on this computer, as in a browser), and the window's size and place.
- **Local agents** (below): the AI coding tools on your computer, Claude Code, Codex, OpenCode, Antigravity and Copilot CLI, working for your bots on your own plans.
- **New versions, in the app:** the app downloads a new version by itself, shows what's new, and installs it when you restart (or the next time you quit). **Check for updates…** is in the app menu (File, or BotDesk on macOS).

Your bots don't run in the app: they live on the server and keep working when the app is closed. How and why: [ADR 0031](../../docs/adr/0031-desktop-app.md).

## Local agents

A bot can use a **Local agent**: an AI tool installed on your computer, signed in with your own plan, instead of an API key on the server ([ADR 0033](../../docs/adr/0033-local-agents-on-the-desktop.md), the [contract](../../docs/architecture/local-agents-contract.md)). When a message reaches that bot, the server queues a **Local turn**; this app takes it, runs the tool in the bot's folder, streams its reply and steps back to the thread, and finishes it.

- **Linking:** in BotDesk's settings, link this computer. The page hands the app a desktop token; the app checks it with the server, then keeps it encrypted with the system's keychain (`safeStorage`). The token never goes back to the page. Without a keychain (some Linux setups) it's kept in memory only, and the page says so: link again after a restart.
- **Which tools:** the app looks for `claude`, `codex`, `opencode`, `agy` and `copilot` where a terminal would, checks each one's version and sign-in, and reports them with their models. It checks again every 10 minutes while linked, and when you ask. It never reads the tools' own credential files. VS Code's `copilot` shim is skipped.
- **Where they work:** in a folder per bot inside `~/BotDesk` (you can choose another folder).
- **The bot's own tools:** during its turn the AI tool can also use what the bot has in BotDesk (Gmail, its MCP servers, skills, handing work to a teammate). The app offers them on a secret address on this computer that lasts one turn, and passes each call to your server, which decides what needs your approval and does the work. Your accounts' tokens never reach this computer, and nothing is written to the tools' own settings. With a server from before this, turns run without them.
- **Files both ways** ([ADR 0057](../../docs/adr/0057-files-between-your-computer-and-the-chat.md)): the AI tool can put a file it made into the chat, and get a copy of one people attached, in `from-botdesk/` in the bot's folder. Only files inside that folder leave the computer, never ones that look like keys, passwords or a tool's settings, and a copy never replaces a file (`file-tools.ts`).
- **Asking first:** the tools run in their asking mode. Each risky step (a command, an edit, a fetch) becomes an approval in the thread, and the tool waits for your answer. A bot set to Read only runs Claude Code in plan mode and Codex in its read-only sandbox.
- **No way around the questions through config files:** a tool's own settings could allow steps without asking, and an agent could write such a file into its folder for its next turn.
  - Claude Code runs without user, project and local settings files (`--setting-sources ""`), so their allow rules and hooks don't apply. Your organization's managed settings still do. Sign-in isn't a setting and keeps working, but `env` or `apiKeyHelper` set in your `settings.json` isn't used for BotDesk's turns.
  - OpenCode gets BotDesk's permissions as inline config, which outranks config files, and reads no project config (`OPENCODE_DISABLE_PROJECT_CONFIG=1`): an agent's own permissions in a project `opencode.json` would outrank the inline ones. Your global OpenCode config still applies. Its Code Mode is off, because programs written there can fetch from the web without asking; your own MCP servers, which OpenCode 2 only offers through it, aren't used for BotDesk's turns.
  - Codex gets its approval policy and sandbox with each turn, which outrank its config files. It can't keep a program open to type into: that's asked about once, and what's typed later isn't.
  - Any question that touches an AI tool's settings or git's files is asked as the riskiest kind (`other`), whatever the agent called it: `.claude/`, `.claude.json`, `.mcp.json`, `.codex/`, `opencode.json(c)`, `.opencode/`, `~/.config/opencode/`, `.gemini/`, `.copilot/`, `.github/copilot-*`, `.vscode/`, `.git/`, `.agent(s)/`. `CLAUDE.md` and `AGENTS.md` are plain instructions and aren't on the list.
  - Not covered: rules you've set in a tool's own home folder (such as Codex's `~/.codex/rules`, or Copilot CLI's and Antigravity's own settings) still apply. A command whose text doesn't name such a file (a script that writes one) isn't recognised, though running it is a question of its own.
- **While you're away:** the computer doesn't go to sleep by itself while a turn works (the screen may turn off; closing a laptop still puts it to sleep). After sleep the app tells the server at once that its turns go on, and neither time asleep nor waiting for a person counts for a turn's time limit. A turn that waits long for a person ends its agent and goes on once they've decided, and one that was cut off by closing the app goes on when it's open again, both in the agent's own session, where the server can do that. When your Claude or Codex plan reaches its limit, the app tells the server when it resets, and gets the turn again then ([ADR 0040](../../docs/adr/0040-local-turns-wait-and-resume.md)).
- **Limits:** two turns at work at a time, and six with those that only wait for a person or a teammate; each turn stops at the bot's time limit. Quitting the app stops every tool process; with an older server, running turns finish as "the app was closed".

### Trying local agents while developing

1. Start the API and the web app (`pnpm dev:web`), then the desktop app against them:

   ```bash
   BOTDESK_SERVER_URL=http://localhost:3000 pnpm --filter @botdesk/desktop start
   ```

   On Windows PowerShell: `$env:BOTDESK_SERVER_URL="http://localhost:3000"; pnpm --filter @botdesk/desktop start`.
2. Sign in, open the local agents settings, and link this computer. With a local server, the app also accepts an API on another localhost port.
3. Pick a ready tool and model for a bot, then message it.

OpenCode's free models cost nothing, so they're the easiest way to see a real turn. `BOTDESK_REAL_OPENCODE=1 pnpm --filter @botdesk/desktop exec playwright test tests/local-agents/real-opencode.spec.ts` runs one in a temp folder.

## Using it

Install it and sign in: the app opens BotDesk at `https://botdesk-team.vercel.app` straight away, on sign-in if you're signed out, then on your team's home. It never asks for a server address. If the server can't be reached, it says so and tries again every 15 seconds.

### Your own server

The app always opens the public server. To use BotDesk on a server you run yourself, build your own app:

1. Change `SERVER` in `src/main.ts` to your server's `https://` address.
2. Change `publish` in `electron-builder.config.cjs` to your own GitHub repository. Otherwise your installed apps would update themselves to the public build.
3. Build the installer (below).

## Developing

From the repo root:

```bash
pnpm --filter @botdesk/desktop start
```

That compiles the app (TypeScript, with `tsc`) into `dist/` and opens it. It opens the public server, like the installed app. To try something else (these work only while developing, never in the installed app):

| Environment variable | What it does |
|---|---|
| `BOTDESK_SERVER_URL=http://localhost:3000` | Opens that server instead, here the web app's dev server (`pnpm dev:web`). It must be `https://`, or `http://` on this computer |
| `BOTDESK_USER_DATA=C:\some\folder` | Keeps settings and sign-in in that folder instead of the usual one |
| `BOTDESK_AGENTS_PATH=C:\some\folder` | Looks for local agents' tools only in these folders (separated like `PATH`); the tests use an empty one |
| `BOTDESK_FAKE_UPDATE=1` | Plays a pretend update: a newer version is found, downloads over about 6 seconds, and is ready to install. Installing only logs. For building the page's update notice |

Start at login only works in the installed app.

**Where things are:**

| File | What it does |
|---|---|
| `src/main.ts` | Starts the app: the server it opens (`SERVER`), the window, the tray, notifications, local agents, updates |
| `src/rules.ts` | The fixed rules, as plain functions: allowed addresses, what the page may send, who may use the bridge |
| `src/safety.ts` | Keeps the window on the server; other links open in your browser; permissions (only the microphone and copying, for the server's own pages) |
| `src/preload.ts`, `src/bridge.ts` | The bridge: `window.botdesk` in the page (`isDesktop`, `version`, `notify`, `setWaitingCount`, `localAgents`, `updates`), and the main process's checks of every message |
| `src/updates.ts`, `src/auto-update.ts` | New versions: the update state as plain functions, and electron-updater (or the pretend update) feeding it |
| `src/local-agents/` | Local agents. `local-agents.ts` is the module the app uses; `runner.ts` takes and runs turns; `agents/` has one adapter per tool (Claude Code, Codex, and ACP for OpenCode, Antigravity and Copilot CLI); `process/` finds and starts programs safely; `mcp-server.ts` is the turn's local MCP server, where `permission-mcp.ts` turns Claude Code's questions into approvals and `bot-tools.ts` offers the bot's own tools. Only `index.ts` imports Electron |
| `src/command/` | The `botdesk` command: the same local agents without a window, on a computer that's always on ([below](#the-botdesk-command)). Never part of the installers |
| `src/static/` | The "Can't reach BotDesk" screen |
| `apps/web/src/lib/desktop.ts` | The web app's side: the only code that touches `window.botdesk`, and does nothing in a browser |
| `apps/web/src/features/shell/desktop-approvals.tsx` | Sends the waiting count and new approvals to the bridge |

**Tests:** `pnpm --filter @botdesk/desktop test` builds the app and runs `tests/` with Playwright: the rules and the update states as plain functions; local agents in `tests/local-agents/` against fake tools (`fixtures/`: small Node scripts that speak like Claude Code, Codex and ACP agents) and a fake BotDesk server; and the real app, opened against a tiny local server (the bridge, linking, the pretend update) and against an address where nothing answers (the "Can't reach BotDesk" screen, which can't use the bridge). No test starts the AI tools installed on your computer, except the opt-in OpenCode one. `pnpm --filter @botdesk/desktop typecheck` checks the types.

**Icons and installer pictures** come from the logo in [docs/design/logo](../../docs/design/logo/README.md). If the logo changes, run `pnpm --filter @botdesk/desktop icons` (it draws them with your installed Chrome) and commit `build/` and `assets/`.

## The `botdesk` command

For a computer without a window ([ADR 0052](../../docs/adr/0052-bots-that-work-while-your-laptop-is-closed.md); for people: [Bots that work while your laptop is closed](../../docs/always-on-computer.md)). `src/command/` is a second way into the same code: `cli.ts` reads the words, `run.ts` starts `LocalAgents` with a terminal around it, `service.ts` hands it to systemd or launchd, and `link-file.ts` keeps the token in a file, which only the command does. It loads nothing but Node.js's own modules and never Electron, and the app never loads `src/command/`; `tests/command/separate.spec.ts` checks both.

- **Try it against your own server:** `pnpm --filter @botdesk/desktop build`, then `node apps/desktop/dist/command/main.js link <code> --server http://localhost:8000` with a code from the page, and `node apps/desktop/dist/command/main.js run`. It uses your home folder; set `HOME` (on Windows `USERPROFILE`) to another one to keep them apart.
- **Pack it:** `pnpm --filter @botdesk/desktop pack:command` writes `release/botdesk-command.tgz`: about 40 files, no dependencies.
- **Tests:** `tests/command/` runs the compiled command against the fake server. With `BOTDESK_COMMAND_ARCHIVE` set, `real-service.spec.ts` also installs it as a service for the signed-in user; that's for GitHub's machines.

## Building the installer

```bash
pnpm --filter @botdesk/desktop dist
```

This makes the installer for the system you're on in `apps/desktop/release/`: on Windows, `BotDesk-Setup-<version>.exe` (about 116 MB). It asks where to install, whether for you only or for everyone on the computer, shows the MIT license, and adds Start-menu and desktop shortcuts. `release/win-unpacked/BotDesk.exe` runs the app without installing it.

Release builds switch off Electron's ways of running it as plain Node.js or with a debugger, load only the packed app, check that the packed files are the ones shipped, and encrypt cookies with the system's keys (Electron fuses, in `electron-builder.config.cjs`).

## Releases and updates

Push a tag like `desktop-v0.2.0` (matching `version` in `package.json`) and GitHub Actions builds the Windows, macOS and Linux installers and publishes them together as a GitHub Release. Installed apps check that repository for updates when they start, every 6 hours, and from **Check for updates…**; they download a new version by themselves and tell the page (`window.botdesk.updates`: the version, its release notes as plain text, a link to its release page, and the download's progress). It installs when you restart from the page or the menu, or the next time you quit. When it's ready and the window is out of sight, one notification says so. Step by step, and what to do about code signing: **[docs/desktop/signing-and-releases.md](../../docs/desktop/signing-and-releases.md)**.

**Not signed yet.** Until the owner gets code-signing certificates, Windows shows "Windows protected your PC" (click **More info → Run anyway**) and macOS says it can't check the app (right-click → **Open**, or `xattr -cr /Applications/BotDesk.app`). Unsigned Mac apps don't update themselves.

## Later

- **App sign-ins in your normal browser** (ADR 0031 §6): connecting Gmail or an MCP server from the desktop app needs a one-time hand-off from the server, designed and reviewed in its own step.
- A "local" mode, with BotDesk running on your own computer: it needs its own ADR.
