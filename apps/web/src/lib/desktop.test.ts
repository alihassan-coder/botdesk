import { afterEach, describe, expect, it, vi } from "vitest";
import { isDesktop, notifyOnDesktop, setDesktopWaitingCount } from "./desktop";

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
