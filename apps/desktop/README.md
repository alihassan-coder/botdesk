# @botdesk/desktop

The BotDesk desktop app for Windows, macOS and Linux, built with Electron. It's **a window onto BotDesk at https://botdesk-app.vercel.app**: the window shows the web app, the same screens as in a browser, and the app adds what a browser tab can't:

- **Approval notifications:** when a bot asks for approval, a system notification says who and what. Clicking it opens Approvals. (Not while the BotDesk window is in front: you can see it there already.)
- **The waiting count:** how many approvals wait for you, as a number on the Dock icon (macOS), a dot on the taskbar icon (Windows), and in the tray icon's tooltip.
- **A tray icon:** closing the window keeps BotDesk running in the tray (the menu bar on macOS), so notifications still arrive. Its menu has Open BotDesk, Start at login (off until you turn it on) and Quit BotDesk.
- **Remembered:** your sign-in (one Session on this computer, as in a browser), and the window's size and place.

Your bots don't run in the app: they live on the server and keep working when the app is closed. How and why: [ADR 0031](../../docs/adr/0031-desktop-app.md).

## Using it

Install it and sign in: the app opens BotDesk at `https://botdesk-app.vercel.app` straight away, on sign-in if you're signed out, then on your team's home. It never asks for a server address. If the server can't be reached, it says so and tries again every 15 seconds.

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

Start at login only works in the installed app.

**Where things are:**

| File | What it does |
|---|---|
| `src/main.ts` | Starts the app: the server it opens (`SERVER`), the window, the tray, notifications, updates |
| `src/rules.ts` | The fixed rules, as plain functions: allowed addresses, what the page may send |
| `src/safety.ts` | Keeps the window on the server; other links open in your browser; permissions (only the microphone and copying, for the server's own pages) |
| `src/preload.ts`, `src/bridge.ts` | The bridge: `window.botdesk` in the page (four members), and the main process's checks of every message |
| `src/static/` | The "Can't reach BotDesk" screen |
| `apps/web/src/lib/desktop.ts` | The web app's side: the only code that touches `window.botdesk`, and does nothing in a browser |
| `apps/web/src/features/shell/desktop-approvals.tsx` | Sends the waiting count and new approvals to the bridge |

**Tests:** `pnpm --filter @botdesk/desktop test` builds the app and runs `tests/` with Playwright: the rules as plain functions, and the real app opened three times: twice against a tiny local server (it opens the app's home straight away; the bridge and the navigation rules), and once against an address where nothing answers (the "Can't reach BotDesk" screen). `pnpm --filter @botdesk/desktop typecheck` checks the types.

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
