# 0031: The desktop app: a window onto your BotDesk server

- Status: accepted (the owner chose this on 2026-12-08: "the same web code, and the extra desktop features in the desktop folder", with a finished build)
- Date: 2026-12-08
- Based on: [ADR 0001](0001-product-scope-and-deployment.md) (web first; desktop later, on the same API), [ADR 0003](0003-python-backend.md) (our own email and password sign-in, a session cookie), [ADR 0008](0008-free-and-open-source.md) (self-hosted only: every team runs its own BotDesk server)

## Context

The owner wants a desktop app for Windows, macOS and Linux, built with Electron, using the same web code, with features a browser tab can't give.

BotDesk's bots are always on. Runs, routines, webhooks and approvals live on the BotDesk server: the API, the worker and Postgres. They keep going when nobody has the app open. Every team runs its own server; there is no hosted BotDesk.

How the web app reaches the API today:

- It calls the API with the session cookie (`credentials: "include"`). The cookie is `SameSite=Lax` and lasts `SESSION_DAYS`.
- The API's address is fixed when the web app is built (`NEXT_PUBLIC_API_URL`).
- The API accepts only the origins in `WEB_ORIGINS`.

How others do it (read on 2026-12-08):

- **OpenCode** (MIT, `anomalyco/opencode`, `packages/desktop`):
  - It is built with Electron, electron-vite, electron-builder and electron-updater.
  - It packs its shared web app package inside the app and loads it over its own `oc://renderer` address.
  - The desktop app starts the bundled OpenCode server program on the person's computer as a background "sidecar". Its main process adds the server's password to every request, so the screens never see it.
  - It can also connect to OpenCode servers elsewhere.
- **OpenBot** ([our study](../research/openbot.md)): Electron. Its agents run on the person's computer, or on a self-hosted or paid hosted server.

Both put the agent where its work is: a coding agent works on the files on the person's computer. BotDesk's bots work in online apps (Gmail, Slack, the web) and must keep working while the laptop is closed, so their place is the server.

## Decision

1. **A window onto the team's BotDesk server.** `apps/desktop` is an Electron app. Its window loads the BotDesk web app from the team's own server, so:
   - the screens are the web app's, with no copy;
   - the server is unchanged, apart from decision 6;
   - the desktop app holds no bots, runs no agent and keeps no organization data.
2. **The app opens the public server, without asking.** The installed app always opens `https://botdesk-app.vercel.app` ([ADR 0032](0032-public-server-on-vercel.md)), at the app's home; someone signed out gets sign-in, never the landing page.
   - A team that runs its own server changes that address in `apps/desktop/src/main.ts` and builds its own app.
   - While developing, `BOTDESK_SERVER_URL` can point the app at another server, such as the dev server at `http://localhost:3000`.
   - *Changed on 2026-12-08, before the first release, at the owner's request.* The first version asked for the address on first launch ("Connect to your BotDesk"), checked it, and let it be changed from the menu.
3. **Sign in once per device.** The window keeps its storage between launches, so the session cookie survives restarts: one **Session** on that device, as in a browser. Signing out works as on the web.
4. **Fixed safety rules.**
   - Pages run isolated and sandboxed, with no Node.js.
   - The only way from the page to the desktop is a small bridge (the preload script). It has a fixed list of messages, and the main process checks every message.
   - Only the server's own address loads in the window. Every other link opens in the person's normal browser, and pages can't open new windows.
   - The microphone is allowed for the server's address only, for voice input ([ADR 0021](0021-voice-input-and-read-aloud.md)), and so is writing to the clipboard (the Copy buttons). Every other permission is refused.
   - Release builds set Electron's fuses (`@electron/fuses`, through electron-builder's `electronFuses`):
     - they turn off running the app as plain Node.js, `NODE_OPTIONS` and the debugging flags;
     - they turn on the check that the app's packed files are the ones shipped, load only the packed app, and encrypt cookies with the system's keys.
5. **Desktop features, through the bridge.** The web app asks for them through one module, `apps/web/src/lib/desktop.ts`, which does nothing in a normal browser:
   - **Approval notifications:** a notification when an approval waits for you, once per approval on each device, and not while the BotDesk window is in front. Clicking it opens Approvals, where the waiting ones are listed first (there's no page for a single approval).
   - **The waiting count:** how many approvals wait for you, shown on the Dock icon (a number), the taskbar icon (a dot: Windows has no number badge) and the tray icon's tooltip. The web app keeps checking for approvals while the window is hidden in the tray.
   - **A tray icon:** closing the window keeps the app in the tray, so notifications still arrive. Quit from the tray ends it.
   - **Start at login:** off until the person turns it on.
   - **The window's size and place:** remembered between launches.
6. **App sign-ins open in the normal browser.** Connecting an account (a **Connection**, for example Gmail) or signing in to an MCP server goes to the provider's sign-in page in the person's own browser, as the OAuth guidance for native apps asks ([RFC 8252](https://www.rfc-editor.org/rfc/rfc8252)). Google also refuses sign-in inside embedded app windows.
   - **The problem:** the server's sign-in callback reads the session cookie today, and the normal browser doesn't have it.
   - **The fix:** a sign-in started from the desktop app gets a short-lived, one-time hand-off that ties the browser back to the member who started it. The app shows the new Connection when it's done.
   - This touches sign-in security, so it gets its own design and review in the step that builds it.
7. **Releases.**
   - **Installers:** electron-builder makes a Windows installer (NSIS `.exe`, BotDesk-branded, asking where to install), macOS `.dmg`s for Apple Silicon and Intel (plus `.zip`s, which updates use), and a Linux AppImage and `.deb`. A `.dmg` can only be built on a Mac, so CI builds the three.
   - **Updates:** electron-updater updates the app from GitHub Releases.
   - **CI:** a GitHub Actions workflow builds and publishes the installers to one release when a `desktop-v<version>` tag is pushed ([how to release](../desktop/signing-and-releases.md)).
   - **Signing:** builds are unsigned until the owner decides on code signing, so Windows and macOS warn on install. Signing switches on by itself when the certificate secrets are added to the repository. SignPath Foundation signs open-source projects for free on Windows; macOS needs the Apple Developer Program. Unsigned Mac builds are signed ad hoc so Apple Silicon Macs can open them.
8. **Tools.**
   - Electron, electron-builder, electron-updater and `@electron/fuses` (inside electron-builder), all MIT.
   - The main process and the bridge are TypeScript compiled with `tsc`; the "Can't reach BotDesk" screen is a plain HTML page. No bundler: there's nothing to bundle.
   - Playwright (Apache-2.0, already used) opens the app in smoke tests.
9. **Not now: BotDesk running on the person's own computer.** That would mean a server inside the app, as OpenCode and OpenBot do. It would ship Python, the API, the worker, Postgres and a bot browser on three systems, and the bots would stop whenever the computer sleeps. A later "local mode" needs its own ADR. So does a bot using the person's own computer, which the `apps/desktop` README lists for later.

## Considered options

- **The screens packed inside the app, with the server elsewhere** (how OpenCode ships its screens). Rejected:
  - The API's address is fixed when the web app is built, and every team's server has a different one.
  - The `SameSite=Lax` session cookie isn't sent from another origin. It would need `SameSite=None` and the app's origin in `WEB_ORIGINS`.
  - The app's screens and the team's server could be on different versions.
  - Its one gain, opening with no network, doesn't help: without the server there are no bots.
- **Everything on the person's own computer** (decision 9).

## Consequences

- **A server is needed.** The desktop app is only useful with a BotDesk server it can reach: the public server, or a team's own for an app they build themselves.
  - For building and testing, the dev server on the same computer is enough (`BOTDESK_SERVER_URL`).
  - A team's own server must be always on (the [self-hosting guide](../self-hosting/README.md)), as it already must be for the web app.
- **Updates come two ways.**
  - Updating the server updates the desktop app's screens.
  - New installers are needed only for the desktop part: the bridge, the tray and notifications, and Electron's own security updates. Electron ships Chromium fixes often, so automatic updates matter.
  - Installed apps look for updates in the repository's **Latest** release, and the plugin SDK is released from the same repository. Desktop releases are marked Latest when published; an SDK release marked Latest would pause desktop updates until the next desktop release.
- **The web app barely changes.** It gains `lib/desktop.ts` and a few calls to it. No screen is forked.
