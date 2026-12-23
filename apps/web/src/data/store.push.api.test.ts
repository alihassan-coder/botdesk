import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { ANDROID, pushBrowser, SERVER_KEY } from "@/test/push-browser";
import { actions, getStoreSnapshot } from "./store";

const device = (thisDevice = true) => ({ id: "d1", name: "Android phone", addedAt: "2026-12-23T08:00:00Z", thisDevice });
const settings = (devices: unknown[], publicKey = SERVER_KEY) => ({
  status: 200, body: { publicKey, kinds: { approvals: true, finished: true, stuck: true }, devices },
});

describe("notifications on this phone (API)", () => {
  const api = withFakeApi();
  let browser: ReturnType<typeof pushBrowser>;
  const puts = () => api.sent.filter((s) => s.key === "PUT /api/v1/push/device").map((s) => s.body);

  beforeEach(async () => {
    localStorage.clear();
    browser = pushBrowser(ANDROID);
    api.routes["GET /api/v1/push"] = settings([]);
    api.routes["PUT /api/v1/push/device"] = settings([device()]);
    await signInOnApi();
    await actions.keepPush(); // as the app does when it opens
  });
  afterEach(() => browser.restore());

  it("asks the phone first, then tells the server its address", async () => {
    expect(await actions.switchOnPush()).toEqual({ ok: true });
    expect(puts()).toEqual([{ endpoint: "https://push.example/1", keys: { p256dh: "phone-key", auth: "phone-secret" }, name: "Android phone" }]);
    expect(getStoreSnapshot().push?.devices).toEqual([device()]);
  });

  it("stays off, and says so, when they say no", async () => {
    browser.answer = "denied";
    expect(await actions.switchOnPush()).toEqual({ ok: false, error: expect.stringContaining("didn't allow") });
    expect(puts()).toEqual([]);
    expect(browser.registered).toBe(false);
  });

  it("opening BotDesk again changes nothing", async () => {
    await actions.switchOnPush();
    api.routes["GET /api/v1/push"] = settings([device()]);
    await actions.keepPush();
    expect(puts()).toHaveLength(1);
  });

  it("puts a changed address right by itself", async () => {
    await actions.switchOnPush();
    api.routes["GET /api/v1/push"] = settings([device()]);
    browser.endpoint = null; // the browser dropped it
    await actions.keepPush();
    expect(puts().map((put) => (put as { endpoint: string }).endpoint)).toEqual(["https://push.example/1", "https://push.example/2"]);
  });

  it("follows the server's new key", async () => {
    await actions.switchOnPush();
    api.routes["GET /api/v1/push"] = settings([], `BQ${"A".repeat(85)}`);
    await actions.keepPush();
    expect(puts()).toHaveLength(2);
  });

  it("stays off here once it was switched off from another device", async () => {
    await actions.switchOnPush();
    await actions.keepPush(); // not listed any more
    expect(browser.endpoint).toBeNull();
    expect(puts()).toHaveLength(1);
    await actions.keepPush();
    expect(puts()).toHaveLength(1);
  });

  it("comes back when their sign-in ran out and they sign in again", async () => {
    await actions.switchOnPush();
    await signInOnApi();
    await actions.keepPush();
    expect(puts()).toHaveLength(2);
  });

  it("signing out takes this phone's address away, and signing in doesn't bring it back", async () => {
    await actions.switchOnPush();
    api.routes["POST /api/v1/auth/sign-out"] = { status: 204 };
    await actions.signOut();
    await vi.waitFor(() => expect(browser.registered).toBe(false));
    expect(browser.endpoint).toBeNull();

    await signInOnApi();
    await actions.keepPush();
    expect(puts()).toHaveLength(1);
  });

  it("switches off a device that's already gone", async () => {
    await actions.switchOnPush();
    expect(await actions.switchOffPush("d1")).toEqual({ ok: true }); // the server answers 404
    expect(getStoreSnapshot().push?.devices).toEqual([]);
    expect(browser.endpoint).toBeNull();
  });
});
