import { vi } from "vitest";

export const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
export const ANDROID = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36";
export const WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36";

/** A server key, as `GET /push` gives it (65 bytes, base64url), and its bytes. */
export const SERVER_KEY = `BP${"A".repeat(85)}`;

interface PushBrowser {
  permission: NotificationPermission;
  /** What they answer when the browser asks. */
  answer: NotificationPermission;
  asked: number;
  endpoint: string | null;
  registered: boolean;
  /** Delivers a message from the service worker to the page. */
  fromWorker: (data: unknown, ports?: { postMessage: (said: unknown) => void }[]) => void;
}

/** A browser that can do push, on this device (jsdom can't). Undone by `vi.unstubAllGlobals` and `restore`. */
export function pushBrowser(userAgent: string, start: Partial<PushBrowser> = {}): PushBrowser & { restore: () => void } {
  const listeners = new Set<(event: unknown) => void>();
  let addresses = 0;
  const browser: PushBrowser = {
    permission: "default", answer: "granted", asked: 0, endpoint: null, registered: false,
    fromWorker: (data, ports = []) => listeners.forEach((hear) => hear({ data, ports })),
    ...start,
  };
  let key: ArrayBuffer | null = null;
  const subscription = () => ({
    endpoint: browser.endpoint,
    options: { applicationServerKey: key },
    toJSON: () => ({ endpoint: browser.endpoint, keys: { p256dh: "phone-key", auth: "phone-secret" } }),
    unsubscribe: async () => {
      browser.endpoint = null;
      return true;
    },
  });
  const registration = {
    pushManager: {
      getSubscription: async () => (browser.endpoint ? subscription() : null),
      subscribe: async (options: { applicationServerKey: Uint8Array<ArrayBuffer> }) => {
        key = options.applicationServerKey.buffer;
        browser.endpoint ??= `https://push.example/${++addresses}`;
        return subscription();
      },
    },
    unregister: async () => {
      browser.registered = false;
      return true;
    },
  };
  const serviceWorker = {
    register: async () => {
      browser.registered = true;
      return registration;
    },
    ready: Promise.resolve(registration),
    getRegistration: async () => (browser.registered || browser.endpoint ? registration : undefined),
    addEventListener: (_name: string, hear: (event: unknown) => void) => listeners.add(hear),
    removeEventListener: (_name: string, hear: (event: unknown) => void) => listeners.delete(hear),
  };
  vi.stubGlobal("PushManager", class {});
  vi.stubGlobal("Notification", {
    get permission() {
      return browser.permission;
    },
    requestPermission: async () => {
      browser.asked += 1;
      browser.permission = browser.answer;
      return browser.permission;
    },
  });
  const agent = vi.spyOn(navigator, "userAgent", "get").mockReturnValue(userAgent);
  Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: serviceWorker });
  return Object.assign(browser, {
    restore: () => {
      agent.mockRestore();
      Reflect.deleteProperty(navigator, "serviceWorker");
    },
  });
}

/** An iPhone in a browser tab: no push there until BotDesk is on the home screen. */
export function browserWithoutPush(userAgent: string): () => void {
  const agent = vi.spyOn(navigator, "userAgent", "get").mockReturnValue(userAgent);
  return () => agent.mockRestore();
}
