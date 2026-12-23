import { act, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Toaster } from "@/components/ui/sonner";
import { signInOnApi, withFakeApi } from "@/test/fake-api";
import { ANDROID, browserWithoutPush, IPHONE, pushBrowser, SERVER_KEY, WINDOWS } from "@/test/push-browser";
import { renderUI } from "@/test/render";
import { PushSettingsSection } from "./push-settings";

const KINDS = { approvals: true, finished: true, stuck: true };
const phone = { id: "d1", name: "Android phone", addedAt: "2026-12-23T08:00:00Z", thisDevice: true };
const laptop = { id: "d2", name: "Chrome on Windows", addedAt: "2026-12-20T08:00:00Z", thisDevice: false };
const answer = (devices: unknown[], kinds = KINDS) => ({ status: 200, body: { publicKey: SERVER_KEY, kinds, devices } });
const show = () => renderUI(<><PushSettingsSection /><Toaster /></>);

describe("Settings → Notifications: on your phone (API)", () => {
  const api = withFakeApi();
  let restore = () => {};
  beforeEach(async () => {
    localStorage.clear();
    await signInOnApi();
    api.routes["GET /api/v1/push"] = answer([]);
  });
  afterEach(() => restore());

  it("switches this phone on, tries it, and switches it off", async () => {
    restore = pushBrowser(ANDROID).restore;
    const { user } = show();
    const here = await screen.findByRole("switch", { name: "Tell me on this phone" });
    expect(here).not.toBeChecked();
    expect(screen.queryByText("Tell me when")).not.toBeInTheDocument(); // nothing to choose yet

    api.routes["PUT /api/v1/push/device"] = answer([phone]);
    await user.click(here);
    expect(await screen.findByRole("switch", { name: "Tell me on this phone" })).toBeChecked();

    api.routes["POST /api/v1/push/test"] = { status: 204 };
    await user.click(screen.getByRole("button", { name: "Send me one to try" }));
    expect(await screen.findByText("Sent. It arrives in a few seconds.")).toBeInTheDocument();

    api.routes["DELETE /api/v1/push/devices/d1"] = { status: 204 };
    await user.click(screen.getByRole("switch", { name: "Tell me on this phone" }));
    await vi.waitFor(() => expect(screen.getByRole("switch", { name: "Tell me on this phone" })).not.toBeChecked());
  });

  it("choosing what to hear about saves only that", async () => {
    restore = pushBrowser(WINDOWS).restore;
    api.routes["GET /api/v1/push"] = answer([phone]);
    api.routes["PATCH /api/v1/push/kinds"] = answer([phone], { ...KINDS, finished: false });
    const { user } = show();

    await user.click(await screen.findByRole("switch", { name: "A routine or a long job is done" }));

    await vi.waitFor(() => expect(screen.getByRole("switch", { name: "A routine or a long job is done" })).not.toBeChecked());
    expect(api.sent.at(-1)).toEqual({ key: "PATCH /api/v1/push/kinds", body: { finished: false } });
  });

  it("an iPhone's browser shows the two steps instead of a switch that can't work", async () => {
    restore = browserWithoutPush(IPHONE);
    show();
    const steps = await screen.findByRole("list");
    expect(within(steps).getAllByRole("listitem").map((step) => step.querySelector("p")?.textContent)).toEqual(["1. Tap Share", "2. Choose Add to Home Screen"]);
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  });

  it("over plain http it sends nobody through the home screen steps for nothing", async () => {
    vi.stubGlobal("isSecureContext", false);
    restore = browserWithoutPush(IPHONE);
    show();
    expect(await screen.findByText(/only allow notifications from a secure address/)).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("says how to allow them again when they're blocked, and notices when you did", async () => {
    const browser = pushBrowser(ANDROID, { permission: "denied" });
    restore = browser.restore;
    show();
    expect(await screen.findByRole("status")).toHaveTextContent("Notifications from BotDesk are blocked on this phone.");
    browser.permission = "default";
    act(() => void window.dispatchEvent(new Event("focus")));
    expect(screen.getByRole("switch", { name: "Tell me on this phone" })).toBeInTheDocument();
  });

  it("a computer says where to go on your phone, until a phone is on", async () => {
    restore = pushBrowser(WINDOWS).restore;
    const { unmount } = show();
    expect(await screen.findByRole("heading", { name: "Get BotDesk on your phone" })).toBeInTheDocument();
    unmount();

    api.routes["GET /api/v1/push"] = answer([{ ...phone, thisDevice: false }]);
    show();
    expect(await screen.findByRole("button", { name: "Switch off on Android phone" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Get BotDesk on your phone" })).not.toBeInTheDocument();
  });

  it("switches off another device from here", async () => {
    restore = pushBrowser(ANDROID).restore;
    api.routes["GET /api/v1/push"] = answer([phone, laptop]);
    const { user } = show();
    const button = await screen.findByRole("button", { name: "Switch off on Chrome on Windows" });
    api.routes["DELETE /api/v1/push/devices/d2"] = { status: 204 };
    api.routes["GET /api/v1/push"] = answer([phone]);
    await user.click(button);
    await vi.waitFor(() => expect(screen.queryByText("Chrome on Windows")).not.toBeInTheDocument());
  });

  it("says why when it can't be loaded", async () => {
    restore = pushBrowser(WINDOWS).restore;
    api.routes["GET /api/v1/push"] = { status: 500, body: { detail: "The database is resting." } };
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent("The database is resting.");
  });
});

it("the demo shows it, and says it sends nothing", async () => {
  const { restore } = pushBrowser(WINDOWS);
  const { user } = show();
  await user.click(await screen.findByRole("switch", { name: "Tell me on this computer" }));
  expect(await screen.findByText("The demo doesn't send notifications. Sign up to get yours.")).toBeInTheDocument();
  restore();
});
