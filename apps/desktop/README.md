# @botdesk/desktop

The BotDesk desktop app for Windows, macOS and Linux, built with Electron. It's **a window onto your BotDesk server**: the window shows your server's web app, the same screens as in a browser, and the app adds what a browser tab can't:

- **Approval notifications:** when a bot asks for approval, a system notification says who and what. Clicking it opens Approvals. (Not while the BotDesk window is in front: you can see it there already.)
- **The waiting count:** how many approvals wait for you, as a number on the Dock icon (macOS), a dot on the taskbar icon (Windows), and in the tray icon's tooltip.
- **A tray icon:** closing the window keeps BotDesk running in the tray (the menu bar on macOS), so notifications still arrive. Its menu has Open BotDesk, Start at login (off until you turn it on), Change server… and Quit BotDesk.
- **Remembered:** the server's address, your sign-in (one Session on this computer, as in a browser), and the window's size and place.

Your bots don't run in the app: they live on the server and keep working when the app is closed. How and why: [ADR 0031](../../docs/adr/0031-desktop-app.md).

## Using it

The first time it opens, the installed app asks for your server's address ("Connect to your BotDesk"), suggesting the live server at `https://botdesk-app.vercel.app`. It checks that the address really is a BotDesk server before saving it. To switch later: **Change server…** in the tray menu, or in the File menu (press Alt to show it on Windows and Linux).

Only `https://` addresses are accepted, or `http://` for a server on the same computer.

## Developing

Start the web app first (`pnpm dev:web` from the repo root, on port 3000), then:

```bash
pnpm --filter @botdesk/desktop start
```

That compiles the app (TypeScript, with `tsc`) into `dist/` and opens it. While developing, it opens `http://localhost:3000` without asking. To try something else:

| Environment variable | What it does |
|---|---|
| `BOTDESK_SERVER_URL=https://…` | Opens that server instead (checked by the same rules) |
| `BOTDESK_FORCE_CONNECT=1` | Behaves like a first launch of the installed app: the connect screen |
| `BOTDESK_USER_DATA=C:\some\folder` | Keeps settings and sign-in in that folder instead of the usual one |

Start at login only works in the installed app.

**Where things are:**

| File | What it does |
|---|---|
| `src/main.ts` | Starts the app: the window, the tray, the connect screen, notifications, updates |
| `src/rules.ts` | The fixed rules, as plain functions: allowed addresses, what the page may send |
| `src/safety.ts` | Keeps the window on the server; other links open in your browser; permissions (only the microphone and copying, for the server's own pages) |
| `src/preload.ts`, `src/bridge.ts` | The bridge: `window.botdesk` in the page (four members), and the main process's checks of every message |
| `src/connect-window.ts`, `src/static/` | The "Connect to your BotDesk" and "Can't reach your server" screens |
| `apps/web/src/lib/desktop.ts` | The web app's side: the only code that touches `window.botdesk`, and does nothing in a browser |
| `apps/web/src/features/shell/desktop-approvals.tsx` | Sends the waiting count and new approvals to the bridge |

**Tests:** `pnpm --filter @botdesk/desktop test` builds the app and runs `tests/` with Playwright: the rules as plain functions, and the real app opened three times against a tiny local server (connect screen, connecting, the bridge and the navigation rules). `pnpm --filter @botdesk/desktop typecheck` checks the types.

**Icons and installer pictures** come from the logo in [docs/design/logo](../../docs/design/logo/README.md). If the logo changes, run `pnpm --filter @botdesk/desktop icons` (it draws them with your installed Chrome) and commit `build/` and `assets/`.

## Building the installer

```bash
pnpm --filter @botdesk/desktop dist
```

This makes the installer for the system you're on in `apps/desktop/release/`: on Windows, `BotDesk-Setup-<version>.exe` (about 116 MB). It asks where to install, whether for you only or for everyone on the computer, shows the MIT license, and adds Start-menu and desktop shortcuts. `release/win-unpacked/BotDesk.exe` runs the app without installing it.

Release builds switch off Electron's ways of running it as plain Node.js or with a debugger, load only the packed app, check that the packed files are the ones shipped, and encrypt cookies with the system's keys (Electron fuses, in `electron-builder.config.cjs`).

## Releases and updates

Push a tag like `desktop-v0.1.0` (matching `version` in `package.json`) and GitHub Actions builds the Windows, macOS and Linux installers and publishes them together as a GitHub Release. Installed apps check that repository for updates when they start and every 6 hours. Step by step, and what to do about code signing: **[docs/desktop/signing-and-releases.md](../../docs/desktop/signing-and-releases.md)**.

**Not signed yet.** Until the owner gets code-signing certificates, Windows shows "Windows protected your PC" (click **More info → Run anyway**) and macOS says it can't check the app (right-click → **Open**, or `xattr -cr /Applications/BotDesk.app`). Unsigned Mac apps don't update themselves.

## Later

- **App sign-ins in your normal browser** (ADR 0031 §6): connecting Gmail or an MCP server from the desktop app needs a one-time hand-off from the server, designed and reviewed in its own step.
- A "local" mode, with BotDesk running on your own computer, and a bot that uses your own computer: each needs its own ADR.
