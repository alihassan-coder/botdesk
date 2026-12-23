import { describe, expect, it, vi } from "vitest";
import { DESKTOP_RELEASE, GITHUB_RELEASES } from "@/test/desktop-release";
import { COMMAND_ARCHIVE, downloadPath, fetchDesktopRelease, fileFor, fileForSlug, formatReleaseDate, readDesktopRelease, recommendedDownload } from "./desktop-release";

describe("readDesktopRelease", () => {
  it("takes the newest published desktop release, with one installer per system and build", () => {
    expect(readDesktopRelease(GITHUB_RELEASES)).toEqual(DESKTOP_RELEASE);
  });

  it("skips drafts, pre-releases and other projects' releases", () => {
    const [sdk, draft] = GITHUB_RELEASES;
    expect(readDesktopRelease([sdk, draft])).toBeNull();
    expect(readDesktopRelease([{ ...GITHUB_RELEASES[2], prerelease: true }])).toBeNull();
  });

  it("picks the newest desktop release, whatever order GitHub lists them in", () => {
    const older = { ...GITHUB_RELEASES[2], tag_name: "desktop-v0.0.9", published_at: "2026-11-30T10:00:00Z" };
    expect(readDesktopRelease([older, GITHUB_RELEASES[2]])?.version).toBe("0.1.0");
  });

  it("gives nothing for an answer that isn't a list of releases", () => {
    expect(readDesktopRelease({ message: "API rate limit exceeded" })).toBeNull();
    expect(readDesktopRelease(null)).toBeNull();
    expect(readDesktopRelease([{ tag_name: "desktop-v1.0.0" }])).toBeNull();
  });

  it("knows where the botdesk command's archive is, in a release that has it", () => {
    const [, , release] = GITHUB_RELEASES;
    const url = "https://github.com/alihassan-coder/botdesk/releases/download/desktop-v0.4.0/botdesk-command.tgz";
    const withCommand = { ...release, assets: [...release.assets, { name: COMMAND_ARCHIVE, size: 74_000, browser_download_url: url }] };
    expect(readDesktopRelease([withCommand])).toEqual({ ...DESKTOP_RELEASE, commandUrl: url });
  });

  it("gives nothing for a desktop release with no installers in it yet", () => {
    expect(readDesktopRelease([{ ...GITHUB_RELEASES[2], assets: [] }])).toBeNull();
  });
});

describe("fileFor", () => {
  it("finds the installer for a system and build, or the system's first one", () => {
    expect(fileFor(DESKTOP_RELEASE, "mac", "x64")?.name).toBe("BotDesk-0.1.0-x64.dmg");
    expect(fileFor(DESKTOP_RELEASE, "mac")?.name).toBe("BotDesk-0.1.0-arm64.dmg");
    expect(fileFor(DESKTOP_RELEASE, "linux")?.name).toBe("BotDesk-0.1.0-x86_64.AppImage");
    expect(fileFor(null, "windows")).toBeUndefined();
  });
});

describe("recommendedDownload", () => {
  const names = (pick: ReturnType<typeof recommendedDownload>) => pick && [pick.file.name, pick.alternative?.name];

  it("offers the visitor's system first, and its other build under it", () => {
    expect(names(recommendedDownload(DESKTOP_RELEASE, "windows"))).toEqual(["BotDesk-Setup-0.1.0.exe", undefined]);
    expect(names(recommendedDownload(DESKTOP_RELEASE, "linux"))).toEqual(["BotDesk-0.1.0-x86_64.AppImage", "BotDesk-0.1.0-amd64.deb"]);
  });

  it("gives a Mac Apple silicon, unless the browser says the chip is Intel", () => {
    expect(names(recommendedDownload(DESKTOP_RELEASE, "mac"))).toEqual(["BotDesk-0.1.0-arm64.dmg", "BotDesk-0.1.0-x64.dmg"]);
    expect(names(recommendedDownload(DESKTOP_RELEASE, "mac", "x64"))).toEqual(["BotDesk-0.1.0-x64.dmg", "BotDesk-0.1.0-arm64.dmg"]);
  });

  it("offers nothing to a phone, an unknown system, or without a release", () => {
    expect(recommendedDownload(DESKTOP_RELEASE, "mobile")).toBeNull();
    expect(recommendedDownload(DESKTOP_RELEASE, null)).toBeNull();
    expect(recommendedDownload(DESKTOP_RELEASE, undefined)).toBeNull();
    expect(recommendedDownload(null, "windows")).toBeNull();
  });
});

describe("stable download links", () => {
  it("names every build the same way in every version", () => {
    expect(DESKTOP_RELEASE.files.map(downloadPath)).toEqual([
      "/downloads/windows",
      "/downloads/mac-arm64",
      "/downloads/mac-x64",
      "/downloads/linux-appimage",
      "/downloads/linux-deb",
    ]);
  });

  it("finds the newest release's file for a link, and nothing for an unknown one", () => {
    expect(fileForSlug(DESKTOP_RELEASE, "mac-x64")?.name).toBe("BotDesk-0.1.0-x64.dmg");
    expect(fileForSlug(DESKTOP_RELEASE, "linux-deb")?.name).toBe("BotDesk-0.1.0-amd64.deb");
    expect(fileForSlug(DESKTOP_RELEASE, "beos")).toBeUndefined();
    expect(fileForSlug(null, "windows")).toBeUndefined();
  });
});

describe("formatReleaseDate", () => {
  it("writes the date out, in UTC so server and browser agree", () => {
    expect(formatReleaseDate("2026-12-08T11:48:16Z")).toBe("8 December 2026");
    expect(formatReleaseDate("2026-12-31T23:59:00Z")).toBe("31 December 2026");
  });
});

describe("fetchDesktopRelease", () => {
  it("asks GitHub's releases API and reads the answer", async () => {
    const fetcher = vi.fn(async () => Response.json(GITHUB_RELEASES));

    expect(await fetchDesktopRelease("https://api.github.example/releases", fetcher)).toEqual(DESKTOP_RELEASE);
    expect(fetcher).toHaveBeenCalledWith("https://api.github.example/releases", expect.objectContaining({ headers: expect.any(Object) }));
  });

  it("signs in with a token when there is one", async () => {
    const fetcher = vi.fn<typeof fetch>(async () => Response.json(GITHUB_RELEASES));
    await fetchDesktopRelease("u", fetcher, "test-token-not-real-1234");
    expect(fetcher.mock.calls[0][1]?.headers).toMatchObject({ Authorization: "Bearer test-token-not-real-1234" });
  });

  it("gives nothing when GitHub refuses or can't be reached", async () => {
    expect(await fetchDesktopRelease("u", async () => Response.json({ message: "API rate limit exceeded" }, { status: 403 }))).toBeNull();
    expect(
      await fetchDesktopRelease("u", async () => {
        throw new TypeError("fetch failed");
      }),
    ).toBeNull();
  });
});
