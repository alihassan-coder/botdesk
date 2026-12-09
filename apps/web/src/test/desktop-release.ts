import type { DesktopRelease } from "@/lib/desktop-release";

/** GitHub's answer for the repository's releases, trimmed to the fields BotDesk reads. */
const DOWNLOAD = "https://github.com/alihassan-coder/botdesk/releases/download";

const asset = (tag: string, name: string, size: number) => ({ name, size, browser_download_url: `${DOWNLOAD}/${tag}/${name}` });

export const GITHUB_RELEASES = [
  // The plugin SDK's releases share the repository; they aren't the desktop app.
  {
    tag_name: "sdk-v0.3.0",
    html_url: "https://github.com/alihassan-coder/botdesk/releases/tag/sdk-v0.3.0",
    published_at: "2026-12-09T08:00:00Z",
    draft: false,
    prerelease: false,
    assets: [asset("sdk-v0.3.0", "botdesk_plugin_sdk-0.3.0.tar.gz", 20_000)],
  },
  // A draft is still being built: not offered.
  {
    tag_name: "desktop-v0.2.0",
    html_url: "https://github.com/alihassan-coder/botdesk/releases/tag/untagged-1",
    published_at: null,
    draft: true,
    prerelease: false,
    assets: [asset("desktop-v0.2.0", "BotDesk-Setup-0.2.0.exe", 122_000_000)],
  },
  {
    tag_name: "desktop-v0.1.0",
    html_url: "https://github.com/alihassan-coder/botdesk/releases/tag/desktop-v0.1.0",
    published_at: "2026-12-08T11:48:16Z",
    draft: false,
    prerelease: false,
    assets: [
      asset("desktop-v0.1.0", "BotDesk-0.1.0-amd64.deb", 102_513_176),
      asset("desktop-v0.1.0", "BotDesk-0.1.0-arm64.dmg", 120_007_356),
      asset("desktop-v0.1.0", "BotDesk-0.1.0-arm64.dmg.blockmap", 126_898),
      asset("desktop-v0.1.0", "BotDesk-0.1.0-arm64.zip", 116_420_500),
      asset("desktop-v0.1.0", "BotDesk-0.1.0-x64.dmg", 127_429_257),
      asset("desktop-v0.1.0", "BotDesk-0.1.0-x64.zip", 123_816_623),
      asset("desktop-v0.1.0", "BotDesk-0.1.0-x86_64.AppImage", 126_487_494),
      asset("desktop-v0.1.0", "BotDesk-Setup-0.1.0.exe", 121_986_782),
      asset("desktop-v0.1.0", "BotDesk-Setup-0.1.0.exe.blockmap", 129_098),
      asset("desktop-v0.1.0", "latest-linux.yml", 534),
      asset("desktop-v0.1.0", "latest-mac.yml", 799),
      asset("desktop-v0.1.0", "latest.yml", 343),
    ],
  },
];

const file = (system: "windows" | "mac" | "linux", variant: "x64" | "arm64" | "appimage" | "deb", name: string, size: number) => ({
  system,
  variant,
  name,
  size,
  url: `${DOWNLOAD}/desktop-v0.1.0/${name}`,
});

/** The same release as the pages get it. */
export const DESKTOP_RELEASE: DesktopRelease = {
  version: "0.1.0",
  publishedAt: "2026-12-08T11:48:16Z",
  notesUrl: "https://github.com/alihassan-coder/botdesk/releases/tag/desktop-v0.1.0",
  files: [
    file("windows", "x64", "BotDesk-Setup-0.1.0.exe", 121_986_782),
    file("mac", "arm64", "BotDesk-0.1.0-arm64.dmg", 120_007_356),
    file("mac", "x64", "BotDesk-0.1.0-x64.dmg", 127_429_257),
    file("linux", "appimage", "BotDesk-0.1.0-x86_64.AppImage", 126_487_494),
    file("linux", "deb", "BotDesk-0.1.0-amd64.deb", 102_513_176),
  ],
};
