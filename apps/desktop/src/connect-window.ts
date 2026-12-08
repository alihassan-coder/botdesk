import { BrowserWindow, ipcMain, nativeTheme, type IpcMainEvent, type IpcMainInvokeEvent } from "electron";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { parseServerAddress } from "./rules";
import { openInBrowser } from "./safety";
import type { CheckResult } from "./server-check";

/*
 * The "Connect to your BotDesk" screen (ADR 0031 §2): a small window with a page packed inside the
 * app (static/connect.html). It asks for the server's address once, the main process checks that
 * the address really serves BotDesk, and the app remembers it. "Change server…" opens it again.
 */

let connectWindow: BrowserWindow | null = null;
const page = () => join(__dirname, "static", "connect.html");

interface ConnectScreen {
  /** The address to prefill, and whether a server is already set (then "Cancel" makes sense). */
  current(): { address: string; changing: boolean };
  check(origin: string): Promise<CheckResult>;
  connected(origin: string): void;
}

export function listenToConnectScreen({ current, check, connected }: ConnectScreen): void {
  const fromConnectScreen = (event: IpcMainEvent | IpcMainInvokeEvent) =>
    Boolean(connectWindow && event.sender === connectWindow.webContents && event.senderFrame?.url === pathToFileURL(page()).href);

  ipcMain.handle("connect:start", (event) => (fromConnectScreen(event) ? current() : null));

  ipcMain.handle("connect:submit", async (event, address: unknown): Promise<CheckResult> => {
    if (!fromConnectScreen(event)) return { ok: false, error: "Not allowed." };
    const parsed = parseServerAddress(typeof address === "string" ? address.slice(0, 2048) : "");
    if (!parsed.ok) return parsed;
    const result = await check(parsed.origin);
    if (result.ok) {
      connected(parsed.origin);
      connectWindow?.close();
    }
    return result;
  });

  ipcMain.on("connect:cancel", (event) => {
    if (fromConnectScreen(event)) connectWindow?.close();
  });
}

export function openConnectWindow({ assets, parent, onClosed }: { assets: string; parent: BrowserWindow | null; onClosed(): void }): void {
  if (connectWindow) {
    connectWindow.show();
    connectWindow.focus();
    return;
  }
  const win = new BrowserWindow({
    width: 460,
    height: 560,
    resizable: false,
    maximizable: false,
    fullscreenable: false,
    show: false,
    title: "Connect to your BotDesk",
    icon: join(assets, "icon.png"),
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#0b0b18" : "#ffffff",
    parent: parent ?? undefined,
    modal: parent !== null && process.platform !== "darwin",
    webPreferences: {
      preload: join(__dirname, "connect-preload.js"),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webSecurity: true,
      // Its own in-memory storage: nothing from this screen is kept or shared with the server's pages.
      partition: "botdesk-connect",
    },
  });
  connectWindow = win;
  if (process.platform !== "darwin") win.removeMenu();

  // The screen never navigates; its links open in the normal browser.
  win.webContents.on("will-navigate", (event) => {
    event.preventDefault();
    openInBrowser(event.url);
  });
  win.webContents.setWindowOpenHandler(({ url }) => {
    openInBrowser(url);
    return { action: "deny" };
  });
  win.once("ready-to-show", () => win.show());
  win.on("closed", () => {
    connectWindow = null;
    onClosed();
  });
  void win.loadFile(page());
}
