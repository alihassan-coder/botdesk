import type { DesktopSystem, DesktopVariant } from "@/lib/desktop-release";

/** One build of the desktop app, in the words the downloads use. */
export interface Build {
  label: string;
  detail: string;
  /** Who the main button's download is for: "Version 0.1.0 for …". */
  forWhom: string;
  /** The link to this build from under the main button, when another build of the system is offered first. */
  offer: string;
}

export interface SystemInfo {
  name: string;
  /** What it runs on (Electron 45: Windows 10 and later, macOS 13 Ventura and later, 64-bit Linux). */
  runsOn: string;
  builds: Partial<Record<DesktopVariant, Build>>;
  /** One line under the builds: which build to pick when it isn't obvious, or what to expect after. */
  note: string;
  /** Installing it the first time. `code` in backticks shows as code. Ordered when the steps are a sequence. */
  install: { ordered: boolean; steps: string[] };
}

/** The order the systems are offered in. */
export const SYSTEM_ORDER: DesktopSystem[] = ["windows", "mac", "linux"];

/*
 * The installers aren't code-signed yet (apps/desktop/README.md, "Not signed yet"), so Windows and
 * macOS warn the first time. The steps say so plainly, with the way past each warning.
 */
export const SYSTEMS: Record<DesktopSystem, SystemInfo> = {
  windows: {
    name: "Windows",
    runsOn: "Windows 10 or 11, 64-bit",
    builds: {
      x64: { label: "Installer", detail: "For Windows 10 and 11", forWhom: "Windows 10 and 11", offer: "" },
    },
    // docs/desktop/signing-and-releases.md, "Updates": unsigned Windows builds update; unsigned Mac builds don't.
    note: "It keeps itself up to date: a new version installs the next time you quit the app.",
    install: {
      ordered: true,
      steps: [
        "Open the installer you downloaded.",
        "If Windows says “Windows protected your PC”, click More info, then Run anyway. It warns because the app isn't signed yet.",
        "Choose where to install it. BotDesk opens when it's done: sign in with your BotDesk account.",
      ],
    },
  },
  mac: {
    name: "macOS",
    runsOn: "macOS 13 Ventura or later",
    builds: {
      arm64: {
        label: "Apple silicon",
        detail: "Macs with an M chip, from late 2020 on",
        forWhom: "Macs with Apple silicon",
        offer: "Mac with Apple silicon? Get that version",
      },
      x64: { label: "Intel", detail: "Older Macs with an Intel chip", forWhom: "Macs with Intel", offer: "Have an Intel Mac? Get the Intel version" },
    },
    note: "Not sure which? In the Apple menu, About This Mac lists a Chip on Macs with Apple silicon and a Processor on Intel ones.",
    install: {
      ordered: true,
      steps: [
        "Open the .dmg file and drag BotDesk into Applications.",
        "Open BotDesk. The first time, macOS says it can't check the app, because it isn't signed yet. Close the message.",
        "Open System Settings, then Privacy & Security, and click Open Anyway next to BotDesk. Then sign in.",
        "A Mac doesn't update the app by itself yet: get new versions from this page.",
      ],
    },
  },
  linux: {
    name: "Linux",
    runsOn: "64-bit Linux (x64)",
    builds: {
      appimage: { label: "AppImage", detail: "Runs on most distributions", forWhom: "64-bit Linux, as an AppImage", offer: "Prefer an AppImage? Get it" },
      deb: { label: ".deb package", detail: "For Ubuntu and Debian", forWhom: "Ubuntu and Debian, as a .deb", offer: "On Ubuntu or Debian? Get the .deb" },
    },
    note: "Not sure which? The AppImage runs on most distributions.",
    install: {
      ordered: false,
      steps: [
        "AppImage: let it run as a program (right-click it, Properties, Allow executing, or `chmod +x` it), then open it. If it won't start, install FUSE 2 (the `libfuse2` package).",
        ".deb: open it with your software installer, or run `sudo apt install ./BotDesk-*.deb` in its folder.",
        "Then find BotDesk in your apps and sign in.",
      ],
    },
  },
};
