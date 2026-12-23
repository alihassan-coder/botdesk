import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Toaster } from "@/components/ui/sonner";
import { actions, getStoreSnapshot } from "@/data/store";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { ANDROID, pushBrowser, SERVER_KEY, WINDOWS } from "@/test/push-browser";
import { renderUI } from "@/test/render";
import { LOOKING_EVERY_MS, PhoneNotifications } from "./phone-notifications";

const push = vi.fn();
const router = { push };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const OFFER = "Want your phone to tell you next time?";
const device = { id: "d1", name: "iPhone", addedAt: "2026-12-23T08:00:00Z", thisDevice: false };
const answer = (devices: unknown[]) => ({ status: 200, body: { publicKey: SERVER_KEY, kinds: { approvals: true, finished: true, stuck: true }, devices } });
const waiting = {
  id: "a1", botId: "b1", threadId: "t1", runId: "r1", toolExecutionId: "x1", tool: "demo.send_email", title: "Send an email", summary: "",
  riskClass: "external-send", reason: "", tainted: false, status: "pending", args: {}, finalArgs: null, argsSchema: null, preview: [],
  requestedAt: "2026-12-23T08:00:00Z", expiresAt: "2099-12-26T08:00:00Z", decidedAt: null, decidedBy: null,
};

describe("while BotDesk is open (API)", () => {
  const api = withFakeApi();
  let browser: ReturnType<typeof pushBrowser>;
  const said = () => api.sent.filter((s) => s.key === "POST /api/v1/push/looking").map((s) => (s.body as { looking: boolean }).looking);

  beforeEach(async () => {
    localStorage.clear();
    push.mockClear();
    browser = pushBrowser(WINDOWS);
    await signInOnApi();
    api.routes["GET /api/v1/push"] = answer([device]);
    api.routes["POST /api/v1/push/looking"] = { status: 204 };
  });
  afterEach(() => {
    vi.useRealTimers();
    browser.restore();
  });

  async function open() {
    const shown = renderUI(<><PhoneNotifications /><Toaster /></>);
    await act(async () => void (await vi.waitFor(() => expect(getStoreSnapshot().push).not.toBeNull())));
    return shown;
  }

  it("says you're here while you use it, stops when you do nothing, and starts again at your next move", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await open();
    expect(said()).toEqual([true]);
    await act(() => vi.advanceTimersByTimeAsync(3 * LOOKING_EVERY_MS));
    expect(said()).toEqual([true, true, false]); // a screen left open isn't someone looking
    fireEvent.pointerDown(window);
    expect(said()).toEqual([true, true, false, true]);
  });

  it("says so at once when you look away", async () => {
    await open();
    const hidden = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    fireEvent(document, new Event("visibilitychange"));
    expect(said()).toEqual([true, false]);
    hidden.mockRestore();
  });

  it("says nothing when no device of yours has notifications on", async () => {
    api.routes["GET /api/v1/push"] = answer([]);
    await open();
    fireEvent.pointerDown(window);
    expect(said()).toEqual([]);
  });

  it("goes where a tapped notification points, in the right organization, and tells the service worker", async () => {
    await open();
    const switchOrg = vi.spyOn(actions, "switchOrg");
    const heard = vi.fn();
    act(() => browser.fromWorker({ type: "botdesk.open", path: "/approvals/a1?org=o2" }, [{ postMessage: heard }]));
    expect(switchOrg).toHaveBeenCalledWith("o2");
    expect(push).toHaveBeenCalledWith("/approvals/a1?org=o2");
    expect(heard).toHaveBeenCalled();
    act(() => browser.fromWorker("something else"));
    expect(push).toHaveBeenCalledTimes(1);
  });

  describe("on a phone where they're off", () => {
    beforeEach(() => {
      browser.restore();
      browser = pushBrowser(ANDROID);
      api.routes["GET /api/v1/push"] = answer([]);
    });
    const decide = async (id: string) => {
      const approval = { ...waiting, id };
      api.routes[`GET /api/v1/orgs/o1/approvals/${id}`] = { status: 200, body: approval };
      api.routes[`POST /api/v1/orgs/o1/approvals/${id}/decide`] = {
        status: 200, body: { ...approval, status: "approved", decidedAt: "2026-12-23T08:05:00Z", decidedBy: { id: "u1", name: "Zara" } },
      };
      await act(async () => void (await actions.loadApproval(id)));
      await act(async () => void (await actions.decideApproval(id, "approve")));
    };

    it("offers them after your first decision, once and never again", async () => {
      const { user } = await open();
      expect(screen.queryByText(OFFER)).not.toBeInTheDocument();
      await decide("a1");
      expect(await screen.findByText(OFFER)).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Set it up" }));
      expect(push).toHaveBeenCalledWith("/settings/notifications");
      await vi.waitFor(() => expect(screen.queryByText(OFFER)).not.toBeInTheDocument());

      await decide("a2");
      await new Promise((settled) => setTimeout(settled, 50));
      expect(screen.queryByText(OFFER)).not.toBeInTheDocument();
    });

    it("offers nothing when they're on, or blocked", async () => {
      api.routes["GET /api/v1/push"] = answer([{ ...device, thisDevice: true }]);
      const { unmount } = await open();
      await decide("a1");
      unmount();
      browser.permission = "denied";
      api.routes["GET /api/v1/push"] = answer([]);
      await open();
      await decide("a2");
      expect(localStorage.getItem("botdesk.push.offered")).toBeNull();
    });
  });
});
