/*
 * This browser's side of notifications (ADR 0048): what device this is, whether it can show them, and the
 * address a push service gave it. The only module that touches the service worker (public/sw.js), which is
 * registered when someone switches notifications on here and removed when they switch them off.
 */
import { isDesktop } from "./desktop";
import { detectSystem } from "./detect-system";

/** What the browser hands over for the server to send to. */
export interface PushAddress {
  endpoint: string;
  keys: { p256dh: string; auth: string };
}

/**
 * ready: you can switch it on. home-screen-first: an iPhone or iPad gives notifications only to apps on the home
 * screen (iOS 16.4 and newer). not-secure: over plain http no browser allows them, whatever you do on the phone.
 * blocked: someone said no in the browser's question. desktop-app: it has its own.
 */
export type PushSupport = "ready" | "not-secure" | "home-screen-first" | "blocked" | "unsupported" | "desktop-app";

export type DeviceKind = "iphone" | "android" | "computer";

const WORKER = "/sw.js";
const WORKER_READY_MS = 10_000;

export function deviceKind(): DeviceKind {
  if (/Android/i.test(navigator.userAgent)) return "android";
  if (/iPhone|iPad|iPod/i.test(navigator.userAgent)) return "iphone";
  // An iPad asks for the desktop site and says it's a Mac; Macs have no touch screen.
  return /Macintosh/i.test(navigator.userAgent) && navigator.maxTouchPoints > 1 ? "iphone" : "computer";
}

/** What people call it, for the list of devices: "iPhone", "Android phone", "Chrome on Windows". */
export function deviceName(): string {
  const agent = navigator.userAgent;
  if (deviceKind() === "iphone") return /iPhone|iPod/i.test(agent) ? "iPhone" : "iPad";
  if (deviceKind() === "android") return /Mobile/i.test(agent) ? "Android phone" : "Android tablet";
  const browser = /Edg\//.test(agent) ? "Edge" : /Firefox\//.test(agent) ? "Firefox" : /Chrome\//.test(agent) ? "Chrome" : /Safari\//.test(agent) ? "Safari" : "Browser";
  const systems = { windows: "Windows", mac: "Mac", linux: "Linux", mobile: "phone" };
  const system = detectSystem(navigator);
  return system ? `${browser} on ${systems[system]}` : browser;
}

/** Opened from the home screen (or installed on a computer), not in a browser tab. */
export function isInstalled(): boolean {
  const onIphone = (navigator as { standalone?: boolean }).standalone === true;
  return onIphone || (typeof window.matchMedia === "function" && window.matchMedia("(display-mode: standalone)").matches);
}

export function pushSupport(): PushSupport {
  if (isDesktop()) return "desktop-app";
  if (window.isSecureContext === false) return "not-secure";
  const able = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  if (!able) return deviceKind() === "iphone" && !isInstalled() ? "home-screen-first" : "unsupported";
  return Notification.permission === "denied" ? "blocked" : "ready";
}

/** The browser's own question. Call it first thing in a click: Safari only asks right after one. */
export async function askToNotify(): Promise<boolean> {
  return (await Notification.requestPermission()) === "granted";
}

export const mayNotify = () => pushSupport() === "ready" && Notification.permission === "granted";

/** This browser's address for the server with this key. The same one again, unless the key changed. */
export async function subscribeHere(publicKey: string): Promise<PushAddress> {
  const registration = await navigator.serviceWorker.register(WORKER, { scope: "/", updateViaCache: "none" });
  await workerReady();
  const existing = await registration.pushManager.getSubscription();
  if (existing && keyOf(existing) !== publicKey) await existing.unsubscribe();
  const subscription = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toBytes(publicKey) });
  const { endpoint, keys } = subscription.toJSON();
  if (!endpoint || !keys?.p256dh || !keys.auth) throw new Error("The browser gave no push address.");
  return { endpoint, keys: { p256dh: keys.p256dh, auth: keys.auth } };
}

/** The address this browser has now, if any. */
export async function addressHere(): Promise<string | null> {
  const registration = await navigator.serviceWorker.getRegistration("/");
  return (await registration?.pushManager.getSubscription())?.endpoint ?? null;
}

/** Nothing of ours stays: the address goes, and the service worker with it. */
export async function unsubscribeHere(): Promise<void> {
  if (!("serviceWorker" in navigator)) return;
  const registration = await navigator.serviceWorker.getRegistration("/");
  await (await registration?.pushManager?.getSubscription())?.unsubscribe();
  await registration?.unregister();
}

/** Tapping a notification while BotDesk is open: the service worker asks us to go to its page. */
export function onNotificationOpened(go: (path: string) => void): () => void {
  if (!("serviceWorker" in navigator)) return () => {};
  const { serviceWorker } = navigator;
  const heard = (event: MessageEvent) => {
    const asked = event.data as { type?: unknown; path?: unknown } | null;
    if (asked?.type !== "botdesk.open" || typeof asked.path !== "string") return;
    event.ports[0]?.postMessage("going");
    go(asked.path);
  };
  serviceWorker.addEventListener("message", heard);
  return () => serviceWorker.removeEventListener("message", heard);
}

/** A notification arrived on this device. */
export function onNotified(tell: () => void): () => void {
  if (!("serviceWorker" in navigator)) return () => {};
  const { serviceWorker } = navigator;
  const heard = (event: MessageEvent) => {
    if ((event.data as { type?: unknown } | null)?.type === "botdesk.notified") tell();
  };
  serviceWorker.addEventListener("message", heard);
  return () => serviceWorker.removeEventListener("message", heard);
}

/** `navigator.serviceWorker.ready` never settles when the worker can't start. */
async function workerReady(): Promise<void> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const tooLong = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error("The service worker didn't start.")), WORKER_READY_MS);
  });
  await Promise.race([navigator.serviceWorker.ready, tooLong]).finally(() => clearTimeout(timer));
}

function keyOf(subscription: PushSubscription): string | null {
  const key = subscription.options.applicationServerKey;
  if (!key) return null;
  return btoa(String.fromCharCode(...new Uint8Array(key))).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function toBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const text = atob(base64url.replaceAll("-", "+").replaceAll("_", "/"));
  return Uint8Array.from(text, (char) => char.charCodeAt(0));
}
