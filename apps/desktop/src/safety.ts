import { app, shell, type Session, type WebContents } from "electron";
import { isSameOrigin, isWebLink } from "./rules";

/*
 * The fixed safety rules (ADR 0031 §4). The window is a browser for one site, the team's own
 * BotDesk server: everything else opens in the person's normal browser, or nowhere.
 */

/** Opens a web link in the person's normal browser. Other schemes (file:, smb:, apps) never open. */
export function openInBrowser(url: string): void {
  if (!isWebLink(url)) return;
  shell.openExternal(url).catch((error) => console.warn("[botdesk] Couldn't open the browser:", error));
}

/**
 * Keeps the main window on the server's pages. A link or redirect elsewhere opens in the normal
 * browser instead (signing in to an app, a link in a message); pages can't open windows.
 */
export function keepOnServer(contents: WebContents, serverOrigin: () => string | null): void {
  const leaveFor = (url: string, event: { preventDefault(): void }) => {
    const origin = serverOrigin();
    if (origin && isSameOrigin(url, origin)) return;
    event.preventDefault();
    openInBrowser(url);
  };
  contents.on("will-navigate", (event) => leaveFor(event.url, event));
  contents.on("will-redirect", (event) => {
    if (event.isMainFrame) leaveFor(event.url, event);
  });
  contents.setWindowOpenHandler(({ url }) => {
    openInBrowser(url);
    return { action: "deny" };
  });
}

/** Permissions the BotDesk page may have, from its own server only. */
const ALLOWED = new Set(["media", "clipboard-sanitized-write"]);

/**
 * The microphone (voice input, ADR 0021) and writing to the clipboard (Copy buttons), for the
 * server's own pages only. The camera, screen, location, notifications from the page and every
 * other permission are refused.
 */
export function guardPermissions(session: Session, serverOrigin: () => string | null): void {
  const fromServer = (url: string | undefined) => {
    const origin = serverOrigin();
    return Boolean(origin && url && isSameOrigin(url, origin));
  };
  session.setPermissionRequestHandler((_contents, permission, callback, details) => {
    if (!ALLOWED.has(permission) || !fromServer(details.requestingUrl)) return callback(false);
    if (permission === "media") {
      const types = "mediaTypes" in details ? (details.mediaTypes ?? []) : [];
      return callback(types.length > 0 && types.every((type) => type === "audio"));
    }
    callback(true);
  });
  session.setPermissionCheckHandler((_contents, permission, requestingOrigin, details) => {
    if (!ALLOWED.has(permission) || !fromServer(requestingOrigin)) return false;
    return permission !== "media" || details.mediaType === "audio";
  });
  // USB, serial and HID devices: never. (Screen sharing needs a handler we don't set, so it's refused too.)
  session.setDevicePermissionHandler(() => false);
}

/** Rules for every web page the app ever creates, whatever window it's in. */
export function hardenAllWebContents(): void {
  app.on("web-contents-created", (_event, contents) => {
    // <webview> could load anything with its own settings: none in BotDesk.
    contents.on("will-attach-webview", (event) => event.preventDefault());
  });
}
