import { describe, expect, it } from "vitest";
import { chipFromArchitecture, detectSystem } from "./detect-system";

const UA = {
  windows: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
  mac: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.1 Safari/605.1.15",
  linux: "Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0",
  android: "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Mobile Safari/537.36",
  iphone: "Mozilla/5.0 (iPhone; CPU iPhone OS 19_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.1 Mobile/15E148 Safari/604.1",
  chromebook: "Mozilla/5.0 (X11; CrOS x86_64 16181.61.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36",
};

describe("detectSystem", () => {
  it("reads the system from the browser's user agent", () => {
    expect(detectSystem({ userAgent: UA.windows })).toBe("windows");
    expect(detectSystem({ userAgent: UA.mac })).toBe("mac");
    expect(detectSystem({ userAgent: UA.linux })).toBe("linux");
  });

  it("prefers the platform Chromium browsers report", () => {
    expect(detectSystem({ userAgent: UA.windows, userAgentData: { platform: "macOS", mobile: false } })).toBe("mac");
    expect(detectSystem({ userAgent: "", userAgentData: { platform: "Linux", mobile: false } })).toBe("linux");
  });

  it("knows a phone or tablet can't install the desktop app", () => {
    expect(detectSystem({ userAgent: UA.android })).toBe("mobile");
    expect(detectSystem({ userAgent: UA.iphone })).toBe("mobile");
    expect(detectSystem({ userAgent: UA.android, userAgentData: { platform: "Android", mobile: true } })).toBe("mobile");
    // An iPad asks for the desktop site and says it's a Mac; its touch screen gives it away.
    expect(detectSystem({ userAgent: UA.mac, maxTouchPoints: 5 })).toBe("mobile");
  });

  it("leaves the choice to the visitor when it can't tell, or on a Chromebook", () => {
    expect(detectSystem({ userAgent: UA.chromebook })).toBeNull();
    expect(detectSystem({ userAgent: "" })).toBeNull();
  });
});

describe("chipFromArchitecture", () => {
  it("tells Apple silicon from Intel when the browser says", () => {
    expect(chipFromArchitecture("arm")).toBe("arm64");
    expect(chipFromArchitecture("x86")).toBe("x64");
    expect(chipFromArchitecture(undefined)).toBeNull();
  });
});
