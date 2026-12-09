import type { DesktopSystem } from "./desktop-release";

/** What the visitor's browser runs on: a system the desktop app is for, a phone or tablet, or unknown (null). */
export type DetectedSystem = DesktopSystem | "mobile" | null;

/** The parts of `navigator` this reads. `userAgentData` exists in Chromium browsers only. */
export interface NavigatorHints {
  userAgent: string;
  maxTouchPoints?: number;
  userAgentData?: { platform?: string; mobile?: boolean };
}

const PLATFORMS: Record<string, DetectedSystem> = {
  windows: "windows",
  macos: "mac",
  linux: "linux",
  android: "mobile",
  ios: "mobile",
};

/**
 * The system to offer first on the downloads. A guess the visitor can always change, so it errs
 * towards "unknown": a Chromebook gets the full choice, not a Linux build it may not run.
 */
export function detectSystem({ userAgent, maxTouchPoints = 0, userAgentData }: NavigatorHints): DetectedSystem {
  if (userAgentData?.mobile) return "mobile";
  const platform = userAgentData?.platform?.toLowerCase();
  if (platform && platform in PLATFORMS) return PLATFORMS[platform];

  if (/Android|iPhone|iPad|iPod/i.test(userAgent)) return "mobile";
  if (/Windows/i.test(userAgent)) return "windows";
  // iPads ask for the desktop site and say they're Macs; Macs have no touch screen.
  if (/Macintosh|Mac OS X/i.test(userAgent)) return maxTouchPoints > 1 ? "mobile" : "mac";
  if (/CrOS/i.test(userAgent)) return null;
  if (/Linux|X11/i.test(userAgent)) return "linux";
  return null;
}

/**
 * A Mac's chip, from the architecture Chromium browsers report on request ("arm" or "x86").
 * Safari and Firefox don't say, and every Mac browser claims "Intel" in its user agent, so null
 * means "unknown": offer Apple silicon, the Macs sold since 2020, with Intel one click away.
 */
export function chipFromArchitecture(architecture: string | undefined): "arm64" | "x64" | null {
  if (architecture === "arm") return "arm64";
  if (architecture === "x86") return "x64";
  return null;
}
