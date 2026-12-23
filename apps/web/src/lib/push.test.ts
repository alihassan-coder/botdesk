import { afterEach, describe, expect, it, vi } from "vitest";
import { ANDROID, browserWithoutPush, IPHONE, pushBrowser, SERVER_KEY, WINDOWS } from "@/test/push-browser";
import { addressHere, deviceKind, deviceName, pushSupport, subscribeHere, unsubscribeHere } from "./push";

let restore = () => {};
afterEach(() => {
  restore();
  vi.unstubAllGlobals();
});

const IPAD = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15";

describe("which device this is", () => {
  it.each([
    [IPHONE, 5, "iphone", "iPhone"],
    [IPAD, 5, "iphone", "iPad"],
    [IPAD, 0, "computer", "Safari on Mac"],
    [ANDROID, 5, "android", "Android phone"],
    [ANDROID.replace("Mobile ", ""), 5, "android", "Android tablet"],
    [WINDOWS, 0, "computer", "Chrome on Windows"],
    [`${WINDOWS} Edg/143.0.0.0`, 0, "computer", "Edge on Windows"],
    ["Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0", 0, "computer", "Firefox on Linux"],
  ])("%s", (agent, touch, kind, name) => {
    restore = browserWithoutPush(agent);
    Object.defineProperty(navigator, "maxTouchPoints", { configurable: true, value: touch });
    expect([deviceKind(), deviceName()]).toEqual([kind, name]);
    Reflect.deleteProperty(navigator, "maxTouchPoints");
  });
});

describe("what it can do", () => {
  it("an iPhone's browser tab needs the home screen first; another browser without push can't", () => {
    restore = browserWithoutPush(IPHONE);
    expect(pushSupport()).toBe("home-screen-first");
    restore();
    restore = browserWithoutPush(WINDOWS);
    expect(pushSupport()).toBe("unsupported");
  });

  it("over plain http it's the address that has to change, not the phone", () => {
    vi.stubGlobal("isSecureContext", false);
    restore = browserWithoutPush(IPHONE);
    expect(pushSupport()).toBe("not-secure");
    vi.unstubAllGlobals();
  });

  it("says when it was blocked", () => {
    restore = pushBrowser(ANDROID, { permission: "denied" }).restore;
    expect(pushSupport()).toBe("blocked");
  });
});

describe("this browser's address", () => {
  it("stays the same until the server's key changes, and goes when it's switched off", async () => {
    const browser = pushBrowser(ANDROID);
    restore = browser.restore;
    const first = await subscribeHere(SERVER_KEY);
    expect(first).toEqual({ endpoint: "https://push.example/1", keys: { p256dh: "phone-key", auth: "phone-secret" } });
    expect(await subscribeHere(SERVER_KEY)).toEqual(first);

    const other = await subscribeHere(`BQ${"A".repeat(85)}`);
    expect(other.endpoint).toBe("https://push.example/2");

    await unsubscribeHere();
    expect(await addressHere()).toBeNull();
    expect(browser.registered).toBe(false);
  });

  it("has nothing to take away where there's no push", async () => {
    restore = browserWithoutPush(IPHONE);
    await expect(unsubscribeHere()).resolves.toBeUndefined();
  });
});
