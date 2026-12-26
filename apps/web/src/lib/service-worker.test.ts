import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/* public/sw.js as it's served, run with a stand-in for the worker's `self` (ADR 0048). */
const source = readFileSync(path.join(process.cwd(), "public", "sw.js"), "utf8");
const ORIGIN = "https://botdesk.example";

type Handler = (event: Record<string, unknown>) => void;

interface FakeWindow {
  focused: boolean;
  focus: () => Promise<void>;
  navigate: ReturnType<typeof vi.fn>;
  postMessage: (message: { type?: string; path: string }, ports: MessagePort[]) => void;
}

function startWorker(windows: FakeWindow[] = []) {
  const handlers: Record<string, Handler> = {};
  const showNotification = vi.fn(async () => {});
  const openWindow = vi.fn(async () => null);
  const self = {
    addEventListener: (name: string, handler: Handler) => (handlers[name] = handler),
    skipWaiting: vi.fn(),
    registration: { showNotification },
    location: { origin: ORIGIN },
    clients: { claim: vi.fn(async () => {}), matchAll: vi.fn(async () => windows), openWindow },
  };
  new Function("self", source)(self);
  async function fire(name: string, event: Record<string, unknown>) {
    let work: unknown;
    handlers[name]({ ...event, waitUntil: (promise: unknown) => (work = promise) });
    await work;
  }
  const push = (data: unknown) => fire("push", { data });
  const tap = async (to: unknown) => {
    const close = vi.fn();
    await fire("notificationclick", { notification: { close, data: { path: to } } });
    expect(close).toHaveBeenCalled();
  };
  return { handlers, showNotification, openWindow, push, tap };
}

const message = (said: unknown) => ({ json: () => said });

describe("the service worker", () => {
  it("never answers for the server: it has no fetch handler, so it can't show an old app", () => {
    expect(Object.keys(startWorker().handlers).sort()).toEqual(["activate", "install", "notificationclick", "push"]);
  });

  it("shows what the server says, one per thing", async () => {
    const { push, showNotification } = startWorker();
    await push(message({ v: 1, title: "Scout needs your yes", body: "Send an email", tag: "approval:1", path: "/approvals/1?org=o1" }));
    expect(showNotification).toHaveBeenCalledWith("Scout needs your yes", expect.objectContaining({
      body: "Send an email", tag: "approval:1", data: { path: "/approvals/1?org=o1" },
    }));
  });

  it("tells the windows that are open, so that a quiet one looks again", async () => {
    const quiet: FakeWindow = { focused: false, focus: async () => {}, navigate: vi.fn(), postMessage: vi.fn() };
    const { push } = startWorker([quiet]);
    await push(message({ title: "Scout needs your yes" }));
    expect(quiet.postMessage).toHaveBeenCalledWith({ type: "botdesk.notified" });
  });

  it.each([
    ["nothing", null],
    ["something that isn't JSON", { json: () => { throw new SyntaxError("no"); } }],
    ["a shape from a newer server", message({ v: 9, title: { text: "x" }, blocks: [] })],
    ["null", message(null)],
  ])("still shows something for %s: browsers take the permission away otherwise", async (_what, data) => {
    const { push, showNotification } = startWorker();
    await push(data);
    expect(showNotification).toHaveBeenCalledWith("BotDesk", expect.objectContaining({ body: "Something needs you. Tap to see it.", data: { path: "/home" } }));
  });
});

describe("tapping a notification", () => {
  beforeEach(() => vi.useFakeTimers({ toFake: ["setTimeout"] }));
  afterEach(() => vi.useRealTimers());

  const aWindow = (answers: boolean, focused = false): FakeWindow & { asked: string[] } => {
    const asked: string[] = [];
    return {
      asked, focused, focus: async () => {}, navigate: vi.fn(async () => {}),
      postMessage: ({ path: to }, [port]) => {
        asked.push(to);
        if (answers) port.postMessage("going");
      },
    };
  };

  it("opens the page when BotDesk isn't open", async () => {
    const { tap, openWindow } = startWorker();
    await tap("/approvals/1?org=o1");
    expect(openWindow).toHaveBeenCalledWith("/approvals/1?org=o1");
  });

  it("asks the window that's open to go there, without loading it again", async () => {
    const [behind, inFront] = [aWindow(true), aWindow(true, true)];
    const { tap, openWindow } = startWorker([behind, inFront]);
    await tap("/approvals/1");
    expect(inFront.asked).toEqual(["/approvals/1"]);
    expect(behind.asked).toEqual([]);
    expect(inFront.navigate).not.toHaveBeenCalled();
    expect(openWindow).not.toHaveBeenCalled();
  });

  it("loads the page in that window when it doesn't answer (signed out, or an older app)", async () => {
    const silent = aWindow(false);
    const tapped = startWorker([silent]).tap("/approvals/1");
    await vi.advanceTimersByTimeAsync(1_000);
    await tapped;
    expect(silent.navigate).toHaveBeenCalledWith("/approvals/1");
  });

  it.each(["https://evil.example/x", "//evil.example/x", "javascript:alert(1)", 7, undefined, "https://"])("never leaves this site (%s)", async (to) => {
    const { tap, openWindow } = startWorker();
    await tap(to);
    const [opened] = openWindow.mock.calls[0] as unknown as [string];
    expect(opened).toMatch(/^\/(?!\/)/);
    expect(opened).not.toContain("evil");
  });
});
