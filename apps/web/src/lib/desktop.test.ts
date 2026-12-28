import { afterEach, describe, expect, it, vi } from "vitest";
import { appUpdates, desktopAppVersion, isDesktop, localAgents, notifyOnDesktop, setDesktopWaitingCount } from "./desktop";

type WithBridge = { botdesk?: unknown };

function installBridge() {
  const bridge = { isDesktop: true, version: "0.1.0", notify: vi.fn(), setWaitingCount: vi.fn() };
  (window as WithBridge).botdesk = bridge;
  return bridge;
}

afterEach(() => {
  delete (window as WithBridge).botdesk;
});

describe("the desktop bridge", () => {
  it("in a normal browser there's no bridge, and asking for desktop things does nothing", () => {
    expect(isDesktop()).toBe(false);
    expect(() => notifyOnDesktop({ title: "Approval needed", body: "Scout: Send email", path: "/approvals" })).not.toThrow();
    expect(() => setDesktopWaitingCount(2)).not.toThrow();
  });

  it("something else called botdesk on the page isn't the bridge", () => {
    (window as WithBridge).botdesk = { isDesktop: "yes" };
    expect(isDesktop()).toBe(false);
  });

  it("in the desktop app, notifications and the waiting count go to the bridge", () => {
    const bridge = installBridge();
    expect(isDesktop()).toBe(true);

    notifyOnDesktop({ title: "Approval needed", body: "Scout: Send email", path: "/approvals" });
    setDesktopWaitingCount(3);

    expect(bridge.notify).toHaveBeenCalledWith({ title: "Approval needed", body: "Scout: Send email", path: "/approvals" });
    expect(bridge.setWaitingCount).toHaveBeenCalledWith(3);
  });

  it("keeps within the desktop app's limits: long text is cut, the count stays 0–999", () => {
    const bridge = installBridge();

    notifyOnDesktop({ title: "t".repeat(200), body: "b".repeat(1000), path: "/approvals" });
    setDesktopWaitingCount(5000);
    setDesktopWaitingCount(-2);
    setDesktopWaitingCount(Number.NaN);

    const sent = bridge.notify.mock.calls[0][0];
    expect(sent.title).toHaveLength(120);
    expect(sent.title.endsWith("…")).toBe(true);
    expect(sent.body).toHaveLength(400);
    expect(bridge.setWaitingCount.mock.calls).toEqual([[999], [0], [0]]);
  });
});

/** A desktop app with local agents and updates (0.2+), as apps/desktop's bridge gives them. */
function installFullBridge() {
  const changeListeners: ((state: unknown) => void)[] = [];
  const updateListeners: ((state: unknown) => void)[] = [];
  const localAgents = {
    getState: vi.fn(async (): Promise<unknown> => rawState),
    detect: vi.fn(async () => ({ ...rawState, detecting: true })),
    link: vi.fn(async () => ({ ...rawState, linked: true, desktopId: "d1" })),
    unlink: vi.fn(async () => ({ ...rawState, linked: false, desktopId: null })),
    chooseFolder: vi.fn(async () => ({ ...rawState, folder: "D:\\Work" })),
    openFolder: vi.fn(async () => {}),
    onChange: vi.fn((listener: (state: unknown) => void) => {
      changeListeners.push(listener);
      return unsubscribe;
    }),
  };
  const updates = {
    getState: vi.fn(async () => rawUpdate),
    check: vi.fn(async () => ({ ...rawUpdate, status: "checking" })),
    install: vi.fn(async () => {}),
    onChange: vi.fn((listener: (state: unknown) => void) => {
      updateListeners.push(listener);
      return unsubscribe;
    }),
  };
  const unsubscribe = vi.fn();
  (window as WithBridge).botdesk = { isDesktop: true, version: "0.2.0", notify: vi.fn(), setWaitingCount: vi.fn(), localAgents, updates };
  return { localAgents, updates, unsubscribe, changeListeners, updateListeners };
}

const rawState = {
  computerName: "ALI-PC", platform: "win32", appVersion: "0.2.0", linked: false, desktopId: null, connection: "off",
  folder: "C:\\Users\\ali\\BotDesk", detecting: false, secureStorage: true, activeTurns: [],
  agents: [
    {
      id: "claude-code", name: "Claude Code", version: "2.1.347", status: "ready", detail: "Signed in with your Claude plan",
      signInCommand: "claude", usesApiKey: false, models: [{ id: "sonnet", name: "Sonnet" }],
    },
  ],
};

const rawUpdate = {
  currentVersion: "0.2.0", status: "downloading", version: "0.3.0", releaseNotes: "Faster start", releaseUrl: "https://example.com/r/0.3.0",
  percent: 42.4, checkedAt: "2026-12-18T10:00:00Z", error: null,
};

describe("the desktop app's local agents and updates", () => {
  it("keeps a release link only when it's https, so the page never links to anything else", async () => {
    const bridge = installFullBridge();
    for (const [releaseUrl, kept] of [
      ["https://github.com/alihassan-coder/botdesk/releases/tag/desktop-v0.3.0", "https://github.com/alihassan-coder/botdesk/releases/tag/desktop-v0.3.0"],
      ["javascript:alert(1)", null],
      ["http://example.com/r", null],
      ["file:///C:/evil.exe", null],
      ["not a url", null],
    ] as const) {
      bridge.updates.getState.mockResolvedValueOnce({ ...rawUpdate, releaseUrl });
      await expect(appUpdates.getState()).resolves.toMatchObject({ releaseUrl: kept });
    }
  });

  it("in a browser there are neither, and every call is safe and gives nothing", async () => {
    expect(localAgents.available()).toBe(false);
    expect(appUpdates.available()).toBe(false);
    expect(desktopAppVersion()).toBeNull();
    await expect(localAgents.getState()).resolves.toBeNull();
    await expect(localAgents.link({ desktopId: "d1", token: "bdd_test-not-real-1234", apiOrigin: "https://api.test" })).resolves.toBeNull();
    await expect(localAgents.openFolder()).resolves.toBeUndefined();
    await expect(appUpdates.check()).resolves.toBeNull();
    await expect(appUpdates.install()).resolves.toBeUndefined();
    const stop = localAgents.onChange(() => {});
    expect(() => stop()).not.toThrow();
    expect(() => appUpdates.onChange(() => {})()).not.toThrow();
  });

  it("an app from before local agents (0.1.0) is the desktop, with its version, but has neither", () => {
    installBridge();
    expect(isDesktop()).toBe(true);
    expect(desktopAppVersion()).toBe("0.1.0");
    expect(localAgents.available()).toBe(false);
    expect(appUpdates.available()).toBe(false);
  });

  it("in a newer app, the state comes from the bridge and changes are passed on", async () => {
    const bridge = installFullBridge();
    expect(localAgents.available()).toBe(true);

    const state = await localAgents.getState();
    expect(state).toMatchObject({ computerName: "ALI-PC", platform: "win32", linked: false, desktopId: null, connection: "off" });
    expect(state?.agents[0]).toMatchObject({ id: "claude-code", status: "ready", models: [{ id: "sonnet", name: "Sonnet" }] });

    const input = { desktopId: "d1", token: "bdd_test-not-real-1234", apiOrigin: "https://api.test" };
    await expect(localAgents.link(input)).resolves.toMatchObject({ linked: true, desktopId: "d1" });
    expect(bridge.localAgents.link).toHaveBeenCalledWith(input);
    await expect(localAgents.chooseFolder()).resolves.toMatchObject({ folder: "D:\\Work" });
    await localAgents.openFolder();
    expect(bridge.localAgents.openFolder).toHaveBeenCalled();

    const seen = vi.fn();
    const stop = localAgents.onChange(seen);
    bridge.changeListeners[0]({ ...rawState, connection: "online" });
    expect(seen).toHaveBeenCalledWith(expect.objectContaining({ connection: "online" }));
    stop();
    expect(bridge.unsubscribe).toHaveBeenCalled();
  });

  it("fills in what an app leaves out, and drops tools it doesn't know", async () => {
    const bridge = installFullBridge();
    bridge.localAgents.getState.mockResolvedValueOnce({
      computerName: "Mac", platform: "darwin", linked: true, desktopId: "d2",
      agents: [{ id: "codex", name: "Codex", status: "signed_out" }, { id: "some-new-tool", name: "New", status: "ready" }],
    });
    const state = await localAgents.getState();
    expect(state).toMatchObject({ appVersion: "", connection: "off", folder: "", detecting: false, secureStorage: true, browserKept: false, asksOn: [], activeTurns: [] });
    await expect(localAgents.forgetSites()).resolves.toMatchObject({ browserKept: false }); // an app from before bots had a browser
    await expect(localAgents.stopAsking("example.com")).resolves.toMatchObject({ asksOn: [] });
    expect(state?.agents).toEqual([
      { id: "codex", name: "Codex", version: null, status: "signed_out", detail: null, signInCommand: null, usesApiKey: false, models: [] },
    ]);
  });

  it("an error from the app reads as a plain sentence", async () => {
    const bridge = installFullBridge();
    bridge.localAgents.link.mockRejectedValueOnce(new Error("Error invoking remote method 'local-agents:link': Error: That server isn't the one this window shows."));
    await expect(localAgents.link({ desktopId: "d1", token: "bdd_test-not-real-1234", apiOrigin: "https://evil.test" })).rejects.toThrow(
      /^That server isn't the one this window shows\.$/,
    );
  });

  it("the update's state comes from the bridge, with its progress kept to 0–100", async () => {
    const bridge = installFullBridge();
    expect(appUpdates.available()).toBe(true);
    await expect(appUpdates.getState()).resolves.toEqual({ ...rawUpdate, percent: 42 });

    const seen = vi.fn();
    appUpdates.onChange(seen);
    bridge.updateListeners[0]({ ...rawUpdate, status: "something-new", percent: 140 });
    expect(seen).toHaveBeenCalledWith(expect.objectContaining({ status: "idle", percent: 100 }));

    await appUpdates.install();
    expect(bridge.updates.install).toHaveBeenCalled();
  });
});
