/*
 * The app's fixed rules, as plain functions with no Electron in them, so the tests can check them
 * directly: which server addresses are allowed, which pages may load, and what the page may send
 * over the bridge (ADR 0031 §4).
 */

/** A BotDesk server address as the person typed it, cleaned up to its origin ("https://botdesk.example.com"). */
export type AddressResult = { ok: true; origin: string } | { ok: false; error: string };

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

/**
 * Only https:// addresses, or http:// on this computer (the dev server). A missing scheme means
 * https. Any path is dropped: the window always opens the server's own pages.
 */
export function parseServerAddress(input: string): AddressResult {
  const typed = input.trim();
  if (!typed) return { ok: false, error: "Type your BotDesk server's address." };
  const withScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(typed) ? typed : `https://${typed}`;
  let url: URL;
  try {
    url = new URL(withScheme);
  } catch {
    return { ok: false, error: "That doesn't look like a web address." };
  }
  if (url.username || url.password) return { ok: false, error: "Leave the user name and password out of the address." };
  if (url.protocol === "https:") return { ok: true, origin: url.origin };
  if (url.protocol === "http:" && LOCAL_HOSTS.has(url.hostname)) return { ok: true, origin: url.origin };
  if (url.protocol === "http:") return { ok: false, error: "Use an https:// address. Plain http:// works only for a server on this computer." };
  return { ok: false, error: "Use an https:// address." };
}

/** Whether `url` is a page of the server at `origin`. Anything unparsable is not. */
export function isSameOrigin(url: string, origin: string): boolean {
  try {
    return new URL(url).origin === origin;
  } catch {
    return false;
  }
}

/** Links that may open in the person's normal browser: web pages only, never other schemes (file:, smb:, custom apps). */
export function isWebLink(url: string): boolean {
  try {
    const { protocol } = new URL(url);
    return protocol === "https:" || protocol === "http:";
  } catch {
    return false;
  }
}

/** What the page may ask the desktop to show (ADR 0031 §5). */
export interface Notice {
  title: string;
  body: string;
  /** A page of the server, like "/approvals". */
  path: string;
}

export const NOTICE_LIMITS = { title: 120, body: 400, path: 512 } as const;
export const MAX_WAITING_COUNT = 999;

/**
 * Checks a notification request from the page. Anything not exactly right is refused (null):
 * strings within their limits, and a path on the server itself ("/approvals", never "//elsewhere"
 * or "/\elsewhere", which browsers read as another site).
 */
export function parseNotice(input: unknown, origin: string): Notice | null {
  if (typeof input !== "object" || input === null) return null;
  const { title, body, path } = input as Record<string, unknown>;
  if (typeof title !== "string" || typeof body !== "string" || typeof path !== "string") return null;
  if (!title.trim() || title.length > NOTICE_LIMITS.title || body.length > NOTICE_LIMITS.body) return null;
  if (!isServerPath(path, origin)) return null;
  return { title: title.trim(), body: body.trim(), path };
}

function isServerPath(path: string, origin: string): boolean {
  if (path.length > NOTICE_LIMITS.path || !path.startsWith("/") || path.startsWith("//")) return false;
  // Control characters and backslashes have no place in our paths; "\" can turn into "/".
  if (/[\u0000-\u001f\u007f\\]/.test(path)) return false;
  return isSameOrigin(new URL(path, origin).href, origin);
}

/** The waiting-approvals count from the page: a whole number from 0 to 999, else refused (null). */
export function parseWaitingCount(input: unknown): number | null {
  return typeof input === "number" && Number.isInteger(input) && input >= 0 && input <= MAX_WAITING_COUNT ? input : null;
}

/** "BotDesk", or "BotDesk · 3 approvals waiting": the tray icon's tooltip. */
export function trayTooltip(waiting: number): string {
  if (waiting <= 0) return "BotDesk";
  return `BotDesk · ${waiting} ${waiting === 1 ? "approval" : "approvals"} waiting`;
}

/** What a page served by a BotDesk server looks like, for the connect screen's check. */
export function looksLikeBotdeskPage(html: string): boolean {
  // The web app's root layout sets both (apps/web/src/app/layout.tsx); older servers only the title.
  if (/<meta[^>]+name=["']application-name["'][^>]+content=["']botdesk["']/i.test(html)) return true;
  return /<title>[^<]*\bbotdesk\b[^<]*<\/title>/i.test(html);
}
