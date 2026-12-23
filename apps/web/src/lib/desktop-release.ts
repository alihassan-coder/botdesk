/**
 * The desktop app's downloads (ADR 0031 §7): .github/workflows/desktop.yml publishes each version
 * as a GitHub Release tagged `desktop-v<version>`, with an installer per system. This reads
 * GitHub's list of releases into the newest desktop release and its installers.
 */

export type DesktopSystem = "windows" | "mac" | "linux";

/** Which build of a system: Windows x64, a Mac with Apple silicon (arm64) or Intel (x64), Linux AppImage or .deb. */
export type DesktopVariant = "x64" | "arm64" | "appimage" | "deb";

export interface DesktopFile {
  system: DesktopSystem;
  variant: DesktopVariant;
  name: string;
  url: string;
  /** In bytes. */
  size: number;
}

export interface DesktopRelease {
  version: string;
  publishedAt: string;
  /** The release's page on GitHub, with its notes. */
  notesUrl: string;
  files: DesktopFile[];
  /** Where the `botdesk` command's archive is (ADR 0052). Releases from before it have none. */
  commandUrl?: string;
}

/** The `botdesk` command's archive, by its name in a release and in its stable link, /downloads/botdesk-command.tgz. */
export const COMMAND_ARCHIVE = "botdesk-command.tgz";

/** Where GitHub sends for it when its list of releases can't be read. */
export const LATEST_COMMAND = `https://github.com/alihassan-coder/botdesk/releases/latest/download/${COMMAND_ARCHIVE}`;

/**
 * Where that archive is: at an address of the server's own (COMMAND_ARCHIVE_URL, which the journeys use), else in
 * the newest release. Null when that release has none, so nobody is shown a command that can't be fetched.
 */
export function commandArchive(release: DesktopRelease | null): string | null {
  if (process.env.COMMAND_ARCHIVE_URL) return process.env.COMMAND_ARCHIVE_URL;
  return release ? (release.commandUrl ?? null) : LATEST_COMMAND;
}

/** Desktop releases carry this tag; the plugin SDK's releases in the same repository don't. */
const TAG_PREFIX = "desktop-v";

/** The installers, by file name (electron-builder.config.cjs). Update files (.blockmap, .zip, .yml) are left out. */
const INSTALLERS: { pattern: RegExp; system: DesktopSystem; variant: DesktopVariant }[] = [
  { pattern: /-Setup-.+\.exe$/i, system: "windows", variant: "x64" },
  { pattern: /-arm64\.dmg$/i, system: "mac", variant: "arm64" },
  { pattern: /-x64\.dmg$/i, system: "mac", variant: "x64" },
  { pattern: /\.AppImage$/i, system: "linux", variant: "appimage" },
  { pattern: /\.deb$/i, system: "linux", variant: "deb" },
];

type GithubAsset = { name: string; size: number; browser_download_url: string };
type GithubRelease = { tag_name: string; html_url: string; published_at: string; draft: boolean; prerelease: boolean; assets: GithubAsset[] };

function isPublishedDesktopRelease(value: unknown): value is GithubRelease {
  const release = value as Partial<GithubRelease> | null;
  return (
    typeof release?.tag_name === "string" &&
    release.tag_name.startsWith(TAG_PREFIX) &&
    release.draft === false &&
    release.prerelease === false &&
    typeof release.published_at === "string" &&
    typeof release.html_url === "string" &&
    Array.isArray(release.assets)
  );
}

function installersIn(assets: GithubAsset[]): DesktopFile[] {
  return INSTALLERS.flatMap(({ pattern, system, variant }) => {
    const asset = assets.find((each) => typeof each?.name === "string" && pattern.test(each.name));
    return asset ? [{ system, variant, name: asset.name, url: asset.browser_download_url, size: asset.size }] : [];
  });
}

/** The newest published desktop release with installers in it, from GitHub's list of releases; null if there's none. */
export function readDesktopRelease(releases: unknown): DesktopRelease | null {
  if (!Array.isArray(releases)) return null;
  const newestFirst = releases.filter(isPublishedDesktopRelease).sort((a, b) => b.published_at.localeCompare(a.published_at));
  for (const release of newestFirst) {
    const files = installersIn(release.assets);
    if (files.length === 0) continue;
    const command = release.assets.find((each) => each?.name === COMMAND_ARCHIVE);
    return {
      version: release.tag_name.slice(TAG_PREFIX.length), publishedAt: release.published_at, notesUrl: release.html_url, files,
      ...(command ? { commandUrl: command.browser_download_url } : {}),
    };
  }
  return null;
}

/** The installer for a system (and build, when given), or the system's first, recommended one. */
export function fileFor(release: DesktopRelease | null, system: DesktopSystem, variant?: DesktopVariant): DesktopFile | undefined {
  const files = release?.files.filter((file) => file.system === system) ?? [];
  return (variant && files.find((file) => file.variant === variant)) || files[0];
}

/**
 * The download to offer a visitor first, and the system's other build to offer under it. Macs
 * get Apple silicon unless the browser said the chip is Intel; Linux gets the AppImage, which
 * runs on most distributions. Null for a system the app isn't for, or one nobody could tell.
 */
export function recommendedDownload(
  release: DesktopRelease | null,
  system: string | null | undefined,
  macChip: "arm64" | "x64" | null = null,
): { file: DesktopFile; alternative?: DesktopFile } | null {
  if (system !== "windows" && system !== "mac" && system !== "linux") return null;
  const file = fileFor(release, system, system === "mac" ? (macChip ?? "arm64") : undefined);
  if (!file) return null;
  const alternative = release?.files.find((each) => each.system === system && each.variant !== file.variant);
  return alternative ? { file, alternative } : { file };
}

/** Each build's short name in a stable download link: /downloads/windows, /downloads/mac-arm64… */
export const BUILD_SLUGS = ["windows", "mac-arm64", "mac-x64", "linux-appimage", "linux-deb"] as const;
export type BuildSlug = (typeof BUILD_SLUGS)[number];

const SLUG_OF: Record<string, BuildSlug> = {
  "windows/x64": "windows",
  "mac/arm64": "mac-arm64",
  "mac/x64": "mac-x64",
  "linux/appimage": "linux-appimage",
  "linux/deb": "linux-deb",
};

/** A download's stable link: it always leads to that build in the newest release, whatever the version. */
export function downloadPath(file: Pick<DesktopFile, "system" | "variant">): string {
  return `/downloads/${SLUG_OF[`${file.system}/${file.variant}`]}`;
}

/** The newest release's file for a stable link's build, or undefined for an unknown build or a missing file. */
export function fileForSlug(release: DesktopRelease | null, slug: string): DesktopFile | undefined {
  return release?.files.find((file) => SLUG_OF[`${file.system}/${file.variant}`] === slug);
}

/** A release's date in words, the same on the server and in every browser: "8 December 2026". */
export function formatReleaseDate(iso: string): string {
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(iso));
}

/**
 * Asks GitHub's releases API and reads it. Without a token GitHub allows 60 requests an hour per
 * address (callers cache the answer); a token raises that to 5,000. Null when GitHub refuses or
 * can't be reached, so pages fall back to the releases page instead of failing.
 */
export async function fetchDesktopRelease(url: string, fetcher: typeof fetch = fetch, token?: string): Promise<DesktopRelease | null> {
  try {
    const response = await fetcher(url, {
      headers: {
        Accept: "application/vnd.github+json",
        "User-Agent": "botdesk-web",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      signal: AbortSignal.timeout(8000),
    });
    if (!response.ok) return null;
    return readDesktopRelease(await response.json());
  } catch {
    return null;
  }
}
