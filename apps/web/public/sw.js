/*
 * BotDesk's service worker (ADR 0048): it shows a notification when one arrives, and opens its page when
 * it's tapped. That's all it does. There is no `fetch` handler on purpose: pages and data always come from
 * the server, so an old worker can never show an old app.
 *
 * Browsers keep a worker until they notice a new one, so this one may get messages from a newer server: it
 * uses the fields it knows, and shows something even when it knows none (a browser takes the permission away
 * from a site that gets a push and shows nothing).
 */
const ANSWER_WITHIN_MS = 1000;

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  const { title, body, tag, path } = read(event.data);
  const look = { icon: "/icons/app-icon-192.png", badge: "/icons/badge-96.png" };
  const shown = self.registration.showNotification(title, { body, tag, data: { path }, ...look });
  event.waitUntil(Promise.all([shown, tellWindows()]));
});

/** A window nobody has touched for a while asks the server nothing: something happened, so it looks again. */
async function tellWindows() {
  const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true }).catch(() => []);
  for (const window of windows) window.postMessage({ type: "botdesk.notified" });
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(open(ownPage(event.notification.data?.path)));
});

function read(data) {
  let said = {};
  try {
    said = data.json() ?? {};
  } catch {
    // Nothing in it, or nothing we can read.
  }
  const text = (value, otherwise) => (typeof value === "string" && value ? value : otherwise);
  return {
    title: text(said.title, "BotDesk"),
    body: text(said.body, "Something needs you. Tap to see it."),
    tag: text(said.tag, "botdesk"),
    path: text(said.path, "/home"),
  };
}

/** A page of this site, whatever the message says. */
function ownPage(path) {
  try {
    const url = new URL(path, self.location.origin);
    if (url.origin === self.location.origin) return url.pathname + url.search;
  } catch {
    // Not an address.
  }
  return "/home";
}

/** In the window that's already open, if there is one: BotDesk goes there itself, so nothing you typed is lost. */
async function open(path) {
  const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  const here = windows.find((window) => window.focused) ?? windows[0];
  if (!here) return self.clients.openWindow(path);
  await here.focus().catch(() => {});
  if (await goesThere(here, path)) return;
  await here.navigate(path).catch(() => self.clients.openWindow(path));
}

function goesThere(window, path) {
  return new Promise((resolve) => {
    const { port1, port2 } = new MessageChannel();
    port1.onmessage = () => resolve(true);
    setTimeout(() => resolve(false), ANSWER_WITHIN_MS);
    window.postMessage({ type: "botdesk.open", path }, [port2]);
  });
}
