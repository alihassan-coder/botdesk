import { describe, expect, it, vi } from "vitest";
import { getLatestDesktopRelease } from "@/features/site/latest-release";
import { DESKTOP_RELEASE } from "@/test/desktop-release";
import { GET } from "./route";

vi.mock("@/features/site/latest-release", () => ({ getLatestDesktopRelease: vi.fn() }));

const leadsTo = async (build: string) => {
  const response = await GET(new Request(`https://botdesk.example.com/downloads/${build}`), { params: Promise.resolve({ build }) });
  expect(response.status).toBe(302);
  return response.headers.get("location");
};

describe("/downloads/<build>", () => {
  it("sends npx to the newest release's archive, and never to a page it would take for one", async () => {
    const commandUrl = "https://github.com/alihassan-coder/botdesk/releases/download/desktop-v0.4.0/botdesk-command.tgz";
    vi.mocked(getLatestDesktopRelease).mockResolvedValueOnce({ ...DESKTOP_RELEASE, commandUrl });
    expect(await leadsTo("botdesk-command.tgz")).toBe(commandUrl);
    vi.mocked(getLatestDesktopRelease).mockResolvedValueOnce(null);
    expect(await leadsTo("botdesk-command.tgz")).toBe("https://github.com/alihassan-coder/botdesk/releases/latest/download/botdesk-command.tgz");
  });

  it("sends a browser to an installer, or to the releases page", async () => {
    vi.mocked(getLatestDesktopRelease).mockResolvedValue(DESKTOP_RELEASE);
    expect(await leadsTo("windows")).toMatch(/BotDesk-Setup-0\.1\.0\.exe$/);
    expect(await leadsTo("toaster")).toBe("https://github.com/alihassan-coder/botdesk/releases");
  });
});
