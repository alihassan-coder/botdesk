import { ipcMain, type BrowserWindow, type IpcMainEvent } from "electron";
import { isSameOrigin, parseNotice, parseWaitingCount, type Notice } from "./rules";

interface BridgeOptions {
  window: () => BrowserWindow | null;
  serverOrigin: () => string | null;
  notify: (notice: Notice, origin: string) => void;
  setWaitingCount: (count: number) => void;
}

/**
 * The main process's side of the bridge (preload.ts). A message counts only if it comes from the
 * main window's top page while that page is on the server, and holds exactly what the message
 * allows (rules.ts). Everything else is dropped without an answer.
 */
export function listenToBridge({ window, serverOrigin, notify, setWaitingCount }: BridgeOptions): void {
  const trustedOrigin = (event: IpcMainEvent): string | null => {
    const win = window();
    const origin = serverOrigin();
    const frame = event.senderFrame;
    if (!win || win.isDestroyed() || !origin || !frame) return null;
    if (event.sender !== win.webContents || frame !== win.webContents.mainFrame) return null;
    return isSameOrigin(frame.url, origin) ? origin : null;
  };

  ipcMain.on("botdesk:notify", (event, payload: unknown) => {
    const origin = trustedOrigin(event);
    const notice = origin ? parseNotice(payload, origin) : null;
    if (origin && notice) notify(notice, origin);
  });

  ipcMain.on("botdesk:waiting-count", (event, payload: unknown) => {
    const count = trustedOrigin(event) ? parseWaitingCount(payload) : null;
    if (count !== null) setWaitingCount(count);
  });
}
