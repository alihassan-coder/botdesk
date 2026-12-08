import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { actions } from "@/data/store";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { DesktopApprovals } from "./desktop-approvals";

type WithBridge = { botdesk?: unknown };

/** An approval as the API sends it, from Scout (b1). */
const apiApproval = (id: string, title: string, status = "pending") => ({
  id, runId: "r1", threadId: "t1", botId: "b1", toolExecutionId: `x-${id}`, tool: "demo.send_email",
  title, summary: title, riskClass: "external-send", reason: "", tainted: false,
  args: {}, finalArgs: null, argsSchema: null, preview: [], status,
  requestedAt: "2026-12-08T09:00:00Z", expiresAt: "2026-12-09T09:00:00Z",
  decidedAt: status === "pending" ? null : "2026-12-08T09:05:00Z",
  decidedBy: status === "pending" ? null : { id: "u1", name: "Zara" },
});

const PENDING = "GET /api/v1/orgs/o1/approvals?status=pending";
const refresh = () => act(() => actions.refreshPendingApprovals({ force: true }));

describe("DesktopApprovals, in the desktop app", () => {
  const api = withFakeApi();
  let bridge: { isDesktop: true; version: string; notify: ReturnType<typeof vi.fn>; setWaitingCount: ReturnType<typeof vi.fn> };

  beforeEach(() => {
    bridge = { isDesktop: true, version: "0.1.0", notify: vi.fn(), setWaitingCount: vi.fn() };
    (window as WithBridge).botdesk = bridge;
  });
  afterEach(() => {
    delete (window as WithBridge).botdesk;
  });

  it("shows how many approvals wait, and tells about each new one once", async () => {
    api.routes[PENDING] = { status: 200, body: [apiApproval("a1", "Send email to Sara")] };
    await signInOnApi();
    render(<DesktopApprovals />);
    await refresh();

    expect(bridge.setWaitingCount).toHaveBeenLastCalledWith(1);
    expect(bridge.notify).toHaveBeenCalledTimes(1);
    expect(bridge.notify).toHaveBeenLastCalledWith({ title: "Approval needed", body: "Scout: Send email to Sara", path: "/approvals" });

    // A second one starts waiting: only it is new.
    api.routes[PENDING] = { status: 200, body: [apiApproval("a1", "Send email to Sara"), apiApproval("a2", "Delete the old drafts")] };
    await refresh();
    expect(bridge.setWaitingCount).toHaveBeenLastCalledWith(2);
    expect(bridge.notify).toHaveBeenCalledTimes(2);
    expect(bridge.notify).toHaveBeenLastCalledWith({ title: "Approval needed", body: "Scout: Delete the old drafts", path: "/approvals" });

    // Both decided somewhere else: the count goes back to 0, with no notification.
    api.routes[PENDING] = { status: 200, body: [] };
    api.routes["GET /api/v1/orgs/o1/approvals/a1"] = { status: 200, body: apiApproval("a1", "Send email to Sara", "approved") };
    api.routes["GET /api/v1/orgs/o1/approvals/a2"] = { status: 200, body: apiApproval("a2", "Delete the old drafts", "denied") };
    await refresh();
    expect(bridge.setWaitingCount).toHaveBeenLastCalledWith(0);
    expect(bridge.notify).toHaveBeenCalledTimes(2);
  });

  it("several at once are one notification, and after a restart the same ones aren't told about again", async () => {
    api.routes[PENDING] = { status: 200, body: [apiApproval("a1", "Send email to Sara"), apiApproval("a2", "Delete the old drafts")] };
    await signInOnApi();
    const first = render(<DesktopApprovals />);
    await refresh();

    expect(bridge.notify).toHaveBeenCalledTimes(1);
    expect(bridge.notify).toHaveBeenLastCalledWith({ title: "2 approvals needed", body: "Scout is waiting for your decision.", path: "/approvals" });

    // Leaving the app's pages (signing out) clears the count.
    first.unmount();
    expect(bridge.setWaitingCount).toHaveBeenLastCalledWith(0);

    // As after restarting the app: what was told about is remembered on this device.
    render(<DesktopApprovals />);
    await refresh();
    expect(bridge.setWaitingCount).toHaveBeenLastCalledWith(2);
    expect(bridge.notify).toHaveBeenCalledTimes(1);
  });
});

describe("DesktopApprovals, in a browser", () => {
  const api = withFakeApi();

  it("does nothing: no bridge to call, nothing remembered", async () => {
    api.routes[PENDING] = { status: 200, body: [apiApproval("a1", "Send email to Sara")] };
    await signInOnApi();
    render(<DesktopApprovals />);
    await refresh();

    expect((window as WithBridge).botdesk).toBeUndefined();
    expect(localStorage.getItem("botdesk.desktop.toldApprovals")).toBeNull();
  });
});
