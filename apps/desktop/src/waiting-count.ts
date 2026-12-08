import { app, nativeImage, type BrowserWindow, type NativeImage, type Tray } from "electron";
import { trayTooltip } from "./rules";

let dot: NativeImage | null = null;

/**
 * How many approvals wait for you, where the system shows it: a number on the Dock icon (macOS)
 * or launcher (some Linux desktops), a dot on the taskbar icon (Windows, which has no number badge),
 * and the tray icon's tooltip everywhere.
 */
export function showWaitingCount(count: number, window: BrowserWindow | null, tray: Tray | null, dotFile: string): void {
  tray?.setToolTip(trayTooltip(count));
  if (process.platform === "win32") {
    if (!window || window.isDestroyed()) return;
    dot ??= nativeImage.createFromPath(dotFile);
    window.setOverlayIcon(count > 0 ? dot : null, count > 0 ? trayTooltip(count) : "");
    return;
  }
  app.setBadgeCount(count);
}
