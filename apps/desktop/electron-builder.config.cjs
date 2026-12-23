/**
 * How the installers are built (ADR 0031 §7). `pnpm dist` builds for the system you're on;
 * .github/workflows/desktop.yml builds Windows, macOS and Linux on a `desktop-v*` tag and
 * publishes them to one GitHub Release, where installed apps find their updates.
 *
 * Signing switches itself on when certificates are given as environment variables, and builds stay
 * unsigned otherwise. Which ones, and how to get them: docs/desktop/signing-and-releases.md.
 */

/** A macOS "Developer ID Application" certificate was given (CSC_LINK, on a Mac). */
const macCertificate = process.platform === "darwin" && Boolean(process.env.CSC_LINK);
/** Apple's notarization needs all three; with them, macOS opens the app without a warning. */
const notarize = Boolean(process.env.APPLE_ID && process.env.APPLE_APP_SPECIFIC_PASSWORD && process.env.APPLE_TEAM_ID);

/** @type {import("electron-builder").Configuration} */
module.exports = {
  appId: "dev.botdesk.desktop",
  productName: "BotDesk",
  copyright: "Copyright © 2026 BotDesk contributors",
  directories: { output: "release", buildResources: "build" },
  // The compiled app and its pictures, without the `botdesk` command (its own archive: scripts/pack-command.mjs).
  // electron-builder adds the production dependencies (electron-updater).
  files: ["dist/**/*", "!dist/command/**", "assets/**/*", "package.json"],
  artifactName: "${productName}-${version}-${arch}.${ext}",

  // Electron's built-in switches (ADR 0031 §4): no running as plain Node.js, no NODE_OPTIONS, no
  // debugger flags; only the packed app may load, and only if it's the one shipped; cookies are
  // encrypted with the system's keys.
  electronFuses: {
    runAsNode: false,
    enableNodeOptionsEnvironmentVariable: false,
    enableNodeCliInspectArguments: false,
    enableEmbeddedAsarIntegrityValidation: true,
    onlyLoadAppFromAsar: true,
    enableCookieEncryption: true,
    // Left on: the offline screen is a file inside app.asar, and only Electron's own
    // file:// handler can read inside it. The server's pages can never navigate to file:// (safety.ts).
    grantFileProtocolExtraPrivileges: true,
    // Flipping fuses breaks a Mac app's signature; this signs it again (ad hoc) so it still opens.
    resetAdHocDarwinSignature: true,
  },

  // Installed apps update from this repository's GitHub Releases, tagged desktop-v<version>.
  publish: [{ provider: "github", owner: "alihassan-coder", repo: "botdesk", releaseType: "release", tagNamePrefix: "desktop-v" }],

  win: {
    target: [{ target: "nsis", arch: ["x64"] }],
    icon: "build/icon.ico",
    // Signing: WIN_CSC_LINK (a .pfx, base64) and WIN_CSC_KEY_PASSWORD, read by electron-builder itself.
    // The free route for open-source projects is SignPath Foundation (signpath.org, apply first);
    // it signs in its own CI step instead of with a .pfx here.
  },
  nsis: {
    oneClick: false,
    allowToChangeInstallationDirectory: true,
    perMachine: false, // asks "only for me" (no admin needed) or "anyone who uses this computer"
    createDesktopShortcut: true,
    createStartMenuShortcut: true,
    shortcutName: "BotDesk",
    uninstallDisplayName: "BotDesk",
    installerIcon: "build/icon.ico",
    uninstallerIcon: "build/icon.ico",
    installerHeaderIcon: "build/icon.ico",
    installerSidebar: "build/installerSidebar.bmp",
    uninstallerSidebar: "build/uninstallerSidebar.bmp",
    installerHeader: "build/installerHeader.bmp",
    license: "../../LICENSE",
    runAfterFinish: true,
    deleteAppDataOnUninstall: false,
    artifactName: "${productName}-Setup-${version}.${ext}",
  },

  mac: {
    target: [
      { target: "dmg", arch: ["x64", "arm64"] },
      // Updates on macOS download the .zip, not the .dmg.
      { target: "zip", arch: ["x64", "arm64"] },
    ],
    icon: "build/icon-mac.png",
    category: "public.app-category.productivity",
    // With a certificate: signed with the hardened runtime, and notarized when Apple's details are there.
    // Without: signed ad hoc ("-"), which Apple Silicon Macs need to open the app at all.
    identity: macCertificate ? undefined : "-",
    hardenedRuntime: macCertificate,
    entitlements: "build/entitlements.mac.plist",
    entitlementsInherit: "build/entitlements.mac.plist",
    notarize: macCertificate && notarize,
    extendInfo: {
      NSMicrophoneUsageDescription: "BotDesk uses the microphone only when you speak to a bot (voice input).",
    },
  },
  dmg: {
    title: "BotDesk ${version}",
    background: "build/background.png",
    iconSize: 96,
    window: { width: 540, height: 380 },
    contents: [
      { x: 140, y: 240, type: "file" },
      { x: 400, y: 240, type: "link", path: "/Applications" },
    ],
  },

  linux: {
    target: ["AppImage", "deb"],
    // On Linux the program's name would come from the package name, "@botdesk/desktop", which
    // can't be a file name. The menu entry is botdesk.desktop, named after desktopName in
    // package.json, so the desktop links the running window to it.
    executableName: "botdesk",
    syncDesktopName: true,
    icon: "build/icon.png",
    category: "Office",
    synopsis: "Your team of AI bots, on your desktop",
    description: "The BotDesk desktop app: a window onto your BotDesk server, with approval notifications and a tray icon.",
    maintainer: "BotDesk contributors <alihassan.coder@gmail.com>",
    desktop: {
      entry: {
        Name: "BotDesk",
        Comment: "Your team of AI bots",
        Categories: "Office;Utility;",
      },
    },
  },
  deb: {
    packageName: "botdesk",
    artifactName: "${productName}-${version}-${arch}.${ext}",
  },
};
