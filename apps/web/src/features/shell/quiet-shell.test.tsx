import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { actions, getStoreSnapshot as state } from "@/data/store";
import { QUIET_AFTER_MS, stir } from "@/lib/quiet";
import { apiMe, signInOnApi, withFakeApi } from "@/test/fake-api";
import { useApprovalsPolling } from "./use-approvals-polling";
import { useChatListPolling } from "./use-chat-list-polling";

const desktop = vi.hoisted(() => ({ isIt: false }));
vi.mock("@/lib/desktop", async (original) => ({ ...(await original<typeof import("@/lib/desktop")>()), isDesktop: () => desktop.isIt }));

/* What every page asks by itself, and when it stops (ADR 0061). */

const PENDING = "GET /api/v1/orgs/o1/approvals?status=pending";
const CHATS = "GET /api/v1/orgs/o1/threads";

describe("a page nobody uses", () => {
  const api = withFakeApi();
  const asked = (key: string) => api.sent.filter((r) => r.key === key).length;
  const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

  async function openPage({ workerSleeps = false } = {}) {
    api.routes["POST /api/v1/auth/sign-in"] = { status: 200, body: { ...apiMe, workerSleeps } };
    api.routes[PENDING] = { status: 200, body: [] };
    await signInOnApi();
    vi.useFakeTimers({ toFake: ["setTimeout", "setInterval", "clearTimeout", "clearInterval", "Date"] });
    stir();
    renderHook(() => {
      useApprovalsPolling();
      useChatListPolling();
    });
    await pass(QUIET_AFTER_MS);
    api.sent.length = 0;
  }

  beforeEach(() => {
    desktop.isIt = false;
  });
  afterEach(async () => {
    vi.useRealTimers();
    await actions.signOut();
  });

  it("asks nothing, and asks for approvals and chats at once when somebody is back", async () => {
    await openPage();
    await pass(60 * 60_000);
    expect(api.sent).toEqual([]);

    window.dispatchEvent(new Event("pointermove"));
    await pass(0);
    expect(asked(PENDING)).toBe(1);
    expect(asked(CHATS)).toBe(1);
    await pass(60_000);
    expect(asked(PENDING)).toBeGreaterThan(1); // its own rhythm again
  });

  it("in the desktop app still asks for approvals: that's how you hear of them", async () => {
    desktop.isIt = true;
    await openPage();
    await pass(10 * 60_000);
    expect(asked(PENDING)).toBeGreaterThan(20);
    expect(asked(CHATS)).toBe(0);
  });

  it("in the desktop app lets a server sleep that sleeps by itself", async () => {
    desktop.isIt = true;
    await openPage({ workerSleeps: true });
    expect(state().workerSleeps).toBe(true);
    await pass(10 * 60_000);
    expect(api.sent).toEqual([]);
  });
});
