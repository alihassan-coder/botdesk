import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { getLatestDesktopRelease } from "@/features/site/latest-release";
import { DESKTOP_RELEASE } from "@/test/desktop-release";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { renderUI } from "@/test/render";
import LocalAgentsSettingsPage from "./page";

vi.mock("@/features/site/latest-release", () => ({ getLatestDesktopRelease: vi.fn() }));

describe("Settings → Local agents, on a server", () => {
  const api = withFakeApi();

  it("offers a computer that's always on only once a release holds the command to run there", async () => {
    api.routes["GET /api/v1/desktops"] = { status: 200, body: { desktops: [] } };
    await signInOnApi();
    const page = async (release: typeof DESKTOP_RELEASE & { commandUrl?: string }) => {
      vi.mocked(getLatestDesktopRelease).mockResolvedValueOnce(release);
      const { unmount } = renderUI(await LocalAgentsSettingsPage());
      await screen.findByText(/No computer is linked yet/);
      const offered = screen.queryByRole("button", { name: "Add a computer that's always on" }) !== null;
      unmount();
      return offered;
    };

    expect(await page(DESKTOP_RELEASE)).toBe(false);
    expect(await page({ ...DESKTOP_RELEASE, commandUrl: "https://github.com/a/b/botdesk-command.tgz" })).toBe(true);
  });
});
