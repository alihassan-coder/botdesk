# Desktop app: releases and code signing

How a new version of the BotDesk desktop app reaches people, what they see while the app isn't code-signed, and what to add when you get certificates. The design is [ADR 0031](../adr/0031-desktop-app.md); the app's own guide is [apps/desktop/README.md](../../apps/desktop/README.md).

## Making a release

1. Set the new version in `apps/desktop/package.json` (for example `"version": "0.2.0"`), write what's new in `apps/desktop/release-notes/0.2.0.md` (a few short bullets people can read), and commit both to `main`. The notes open the release page and the app's update notice ("What's new").
2. Tag that commit `desktop-v` + the version, and push the tag:

   ```bash
   git tag desktop-v0.2.0
   git push origin desktop-v0.2.0
   ```

3. GitHub Actions runs **Desktop app** ([.github/workflows/desktop.yml](../../.github/workflows/desktop.yml)). It takes about 15–25 minutes:
   - checks that the tag matches the version in `package.json` (it stops if they differ);
   - makes a draft release for the tag;
   - builds on three computers at once: Windows (`BotDesk-Setup-0.2.0.exe`), macOS (`BotDesk-0.2.0-arm64.dmg` for Apple Silicon and `BotDesk-0.2.0-x64.dmg` for Intel) and Linux (`BotDesk-0.2.0-x86_64.AppImage` and `BotDesk-0.2.0-amd64.deb`), and uploads each to the draft;
   - packs the `botdesk` command for computers that are always on (`botdesk-command.tgz`, [ADR 0052](../adr/0052-bots-that-work-while-your-laptop-is-closed.md)), starts it once, and uploads it too;
   - publishes the release and marks it **Latest** once all of them have finished. If one fails, the release stays a draft, so nobody gets half of it. Fix the problem and run the failed job again, or delete the draft and the tag and start over.
4. The release appears under **Releases** on the repository page. Share that link.

**Updates.** An installed app checks for a newer release when it starts and every 6 hours, downloads it in the background and installs it the next time it quits. It reads the repository's **Latest** release, so keep the newest desktop release marked Latest. (The plugin SDK is released from the same repository; if an SDK release ever becomes Latest, update checks fail quietly until the next desktop release.) On macOS, updates only work for signed builds; until then, Mac users download new versions by hand.

**The command and the web app.** Settings → Local agents shows a command that gets `/downloads/botdesk-command.tgz`, which leads to the newest release's file. While the newest release has no such file (all before 0.4.0), the page doesn't offer it; it does within minutes of a release that has.

**Trying a build without releasing it.** On GitHub: Actions → **Desktop app** → **Run workflow**. The installers are attached to that run (Artifacts, kept 14 days) and no release is made. On your own computer, `pnpm --filter @botdesk/desktop dist` builds the installer for the system you're on into `apps/desktop/release/`.

## While the app isn't signed

Code signing tells Windows and macOS who made an app. Without it, both warn when someone opens the installer. The app itself is the same.

**Windows.** A blue box: "Windows protected your PC". Click **More info**, then **Run anyway**. The browser may also say the file "isn't commonly downloaded"; choose **Keep**. Once the app is installed, it opens normally.

**macOS.** The Mac builds are signed "ad hoc" (no certificate), which Apple Silicon Macs need to open them at all. On first open macOS says Apple "could not verify" BotDesk, or that it "can't be opened". Then either:

- right-click (or Control-click) BotDesk in Applications, choose **Open**, then **Open** again; or
- open **System Settings → Privacy & Security**, scroll down to the message about BotDesk and click **Open Anyway**; or
- in Terminal, run `xattr -cr /Applications/BotDesk.app`, then open it as usual.

If macOS says the app "is damaged and can't be opened", that's the same warning: the `xattr` command above fixes it.

**Linux.** No warnings. The AppImage needs permission to run: right-click → Properties → Allow executing as program, or `chmod +x BotDesk-*.AppImage`. The `.deb` installs with `sudo apt install ./BotDesk-*.deb`.

## Adding certificates later

Signing switches on by itself when the repository has the secrets below, and stays off while they're missing. Add them on GitHub: the repository → **Settings → Secrets and variables → Actions → New repository secret**. Then make a release as above; nothing else changes.

To turn a certificate file into the text a secret holds (base64), in PowerShell:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("C:\path\to\certificate.pfx")) | Set-Clipboard
```

then paste it as the secret's value. On a Mac: `base64 -i certificate.p12 | pbcopy`.

### Windows

| Secret | What goes in it |
|---|---|
| `WIN_CSC_LINK` | The code-signing certificate, a `.pfx` file, as base64 |
| `WIN_CSC_KEY_PASSWORD` | The `.pfx` file's password |

Ways to get one:

- **Free for open-source projects: [SignPath Foundation](https://signpath.org/).** Apply with the repository; once accepted, SignPath signs each release in its own step (their GitHub Action), not with a `.pfx` in the secrets above. That needs a small change to the workflow when you're accepted.
- **Buy a code-signing certificate** from a certificate authority. Since 2023 most new certificates come on a hardware key or in the authority's cloud, not as a `.pfx` file you can export; check before buying that it can be used from GitHub Actions. Microsoft's own cloud signing (Azure Trusted Signing) also works with electron-builder, with a workflow change.

Signed or not, a new app's installer can still show the SmartScreen box for a while, until enough people have installed it.

### macOS

Needs the [Apple Developer Program](https://developer.apple.com/programs/) (a yearly fee). Then:

| Secret | What goes in it |
|---|---|
| `MAC_CSC_LINK` | A **Developer ID Application** certificate exported from Keychain Access as a `.p12` file, as base64 |
| `MAC_CSC_KEY_PASSWORD` | The password you chose when exporting the `.p12` |
| `APPLE_ID` | The email of the Apple account in the developer program |
| `APPLE_APP_SPECIFIC_PASSWORD` | An app-specific password for that account, made at [account.apple.com](https://account.apple.com) → Sign-In and Security → App-Specific Passwords |
| `APPLE_TEAM_ID` | The 10-character Team ID, shown at [developer.apple.com/account](https://developer.apple.com/account) → Membership details |

With the first two, the Mac app is signed. With all five, it's also **notarized**: Apple checks it, and macOS opens it without any warning. Signed Mac builds also update themselves.

### Linux

Nothing to sign.
