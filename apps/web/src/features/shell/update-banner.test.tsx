import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { AppUpdate } from "@/data/types";
import { AppVersionCard } from "@/features/local-agents/app-version-card";
import { idleUpdate, useFakeDesktopApp } from "@/test/desktop-app";
import { renderUI } from "@/test/render";
import { UpdateBanner } from "./update-banner";

const downloading: AppUpdate = { ...idleUpdate, status: "downloading", version: "0.3.0", percent: 42 };
const ready: AppUpdate = {
  ...idleUpdate, status: "ready", version: "0.3.0", percent: 100, releaseNotes: "Local agents.\nAn update notice.",
  releaseUrl: "https://github.com/alihassan-coder/botdesk/releases/tag/desktop-v0.3.0",
};

afterEach(() => sessionStorage.clear());

describe("the desktop app's update notice", () => {
  const app = useFakeDesktopApp();

  it("never shows in a browser", () => {
    renderUI(<UpdateBanner />);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByText(/BotDesk/)).not.toBeInTheDocument();
  });

  it.each(["idle", "checking", "up-to-date", "error", "unsupported"] as const)("says nothing while the update is %s", async (status) => {
    app.install({ update: { ...idleUpdate, status, version: status === "error" ? "0.3.0" : null } });
    renderUI(<><UpdateBanner /><AppVersionCard appVersion="0.2.0" /></>);
    await screen.findByText("BotDesk 0.2.0"); // the app has answered
    expect(screen.queryByText(/is downloading|is ready/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hide until next time" })).not.toBeInTheDocument();
  });

  it("shows the download as it goes, then Restart to update and What's new once it's ready", async () => {
    app.install({ update: downloading });
    const { user } = renderUI(<UpdateBanner />);

    expect(await screen.findByText("BotDesk 0.3.0 is downloading")).toBeInTheDocument();
    expect(screen.getByText("· 42%")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Downloading BotDesk 0.3.0" })).toHaveAttribute("aria-valuenow", "42");
    expect(screen.queryByRole("button", { name: "Restart to update" })).not.toBeInTheDocument();

    app.emitUpdate(ready);
    expect(await screen.findByText("BotDesk 0.3.0 is ready")).toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "What's new" }));
    const notes = screen.getByRole("dialog", { name: "What's new in BotDesk 0.3.0" });
    expect(notes).toHaveTextContent("Local agents.");
    expect(screen.getByRole("link", { name: /The release on GitHub/ })).toHaveAttribute("href", ready.releaseUrl);
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: "Restart to update" }));
    expect(app.updates.install).toHaveBeenCalled();
  }, 15_000);

  it("hides for this session when closed, but a ready update still shows after a hidden download", async () => {
    app.install({ update: downloading });
    const { user, unmount } = renderUI(<UpdateBanner />);
    await user.click(await screen.findByRole("button", { name: "Hide until next time" }));
    expect(screen.queryByText(/is downloading/)).not.toBeInTheDocument();

    app.emitUpdate(ready);
    expect(await screen.findByText("BotDesk 0.3.0 is ready")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Hide until next time" }));
    expect(screen.queryByText(/is ready/)).not.toBeInTheDocument();

    // Opening another window of this session: still hidden.
    unmount();
    renderUI(<><UpdateBanner /><AppVersionCard appVersion="0.2.0" /></>);
    await screen.findByText(/It installs when the app restarts/); // the card knows it's ready…
    expect(screen.queryByText("BotDesk 0.3.0 is ready")).not.toBeInTheDocument(); // …the notice stays hidden
  }, 15_000);
});

describe("the desktop app's version in settings", () => {
  const app = useFakeDesktopApp();

  it("checks for updates and says what it found", async () => {
    app.install();
    app.updates.check.mockResolvedValueOnce({ ...idleUpdate, status: "up-to-date", checkedAt: "2026-12-18T10:00:00Z" });
    const { user } = renderUI(<AppVersionCard appVersion="0.2.0" />);

    expect(await screen.findByText("BotDesk 0.2.0")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Check for updates" }));
    expect(app.updates.check).toHaveBeenCalled();
    expect(await screen.findByText(/You have the newest version\./)).toBeInTheDocument();
  });

  it("offers Restart to update once a new version is ready, and the downloads page when it can't update itself", async () => {
    app.install({ update: ready });
    const { user, unmount } = renderUI(<AppVersionCard appVersion="0.2.0" />);
    expect(await screen.findByText(/BotDesk 0\.3\.0 is ready\. It installs when the app restarts\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Restart to update" }));
    expect(app.updates.install).toHaveBeenCalled();
    unmount();

    app.emitUpdate({ ...idleUpdate, status: "unsupported" });
    renderUI(<AppVersionCard appVersion="0.2.0" />);
    expect(await screen.findByText(/This copy can't update itself/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Update the desktop app" })).toHaveAttribute("href", "/downloads");
  });
});
