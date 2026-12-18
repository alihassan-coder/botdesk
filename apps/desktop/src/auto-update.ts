/*
 * Updates in the app: the installed app downloads new versions from GitHub Releases by itself
 * (electron-builder.config.cjs's `publish`) and installs them on the next quit, or right away when
 * the person restarts from the page or the menu. While developing it can't update; with
 * BOTDESK_FAKE_UPDATE=1 it plays a pretend update instead, so the page's notice can be built.
 */
import { app, dialog, Notification, type BrowserWindow, type MessageBoxOptions } from "electron";
import { autoUpdater } from "electron-updater";
import { FakeUpdater, installOrUndo, menuCheckMessage, Updates, type UpdateEvent, type Updater } from "./updates";

const CHECK_EVERY_MS = 6 * 60 * 60 * 1000;

export interface AutoUpdateOptions {
  window: () => BrowserWindow | null;
  showWindow: () => void;
  icon: string;
  /** Lets the app quit for the installer: ends local turns first, and stops hiding to the tray. */
  beforeInstall: () => Promise<void>;
  /** The installer didn't take over: hide to the tray again, and take local turns again. */
  undoInstall: () => void;
}

export function startUpdates({ window, showWindow, icon, beforeInstall, undoInstall }: AutoUpdateOptions): Updates {
  const currentVersion = app.getVersion();
  const fake = !app.isPackaged && process.env.BOTDESK_FAKE_UPDATE === "1";
  let updates: Updates | null = null;
  const send = (event: UpdateEvent) => updates?.handle(event);

  let updater: Updater;
  if (fake) {
    updater = new FakeUpdater(currentVersion, send);
  } else if (app.isPackaged) {
    updater = electronUpdater(send, beforeInstall, undoInstall);
  } else {
    updater = { check: async () => undefined, install: () => undefined };
  }
  updates = new Updates({ currentVersion, supported: fake || app.isPackaged, updater });

  // One notification per version when it's ready and the window is out of sight; the page shows it otherwise.
  let announced: string | null = null;
  let notice: Notification | null = null;
  updates.onChange((state) => {
    if (state.status !== "ready" || state.version === announced) return;
    announced = state.version;
    const win = window();
    if (win?.isVisible() && win.isFocused()) return;
    if (!Notification.isSupported()) return;
    notice = new Notification({
      title: state.version ? `BotDesk ${state.version} is ready` : "A BotDesk update is ready",
      body: "Restart BotDesk to finish updating, or it updates the next time you quit.",
      icon,
    });
    notice.on("click", showWindow);
    notice.show();
  });

  if (fake || app.isPackaged) {
    void updates.check();
    if (app.isPackaged) setInterval(() => void updates?.check(), CHECK_EVERY_MS).unref();
  }
  if (fake) console.info("[botdesk] BOTDESK_FAKE_UPDATE=1: playing a pretend update.");
  return updates;
}

/** The menu's "Check for updates…": checks now, then says what happened, offering a restart when ready. */
export async function checkFromMenu(updates: Updates, window: () => BrowserWindow | null): Promise<void> {
  const state = await updates.check();
  const { message, detail, restart } = menuCheckMessage(state);
  const options: MessageBoxOptions = {
    type: state.status === "error" ? "warning" : "info",
    title: "Updates",
    message,
    detail,
    buttons: restart ? ["Restart now", "Later"] : ["OK"],
    defaultId: 0,
    cancelId: restart ? 1 : 0,
    noLink: true,
  };
  const win = window();
  const { response } = win ? await dialog.showMessageBox(win, options) : await dialog.showMessageBox(options);
  if (restart && response === 0) await updates.install();
}

/** electron-updater, its events in Updates' shape. Downloads by itself; installs on quit too. */
function electronUpdater(send: (event: UpdateEvent) => void, beforeInstall: () => Promise<void>, undoInstall: () => void): Updater {
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.on("checking-for-update", () => send({ type: "checking-for-update" }));
  autoUpdater.on("update-available", (info) => send({ type: "update-available", info }));
  autoUpdater.on("update-not-available", (info) => send({ type: "update-not-available", info }));
  autoUpdater.on("download-progress", (progress) => send({ type: "download-progress", percent: progress.percent }));
  autoUpdater.on("update-downloaded", (info) => send({ type: "update-downloaded", info }));
  autoUpdater.on("error", (error) => {
    const message = error instanceof Error ? error.message : String(error);
    console.warn("[botdesk] Update failed:", message);
    send({ type: "error", message });
  });
  return {
    check: () => autoUpdater.checkForUpdates(),
    install: () =>
      installOrUndo({
        prepare: beforeInstall,
        // It reports its own failures as "error" events and doesn't quit; the wait below notices.
        start: () => autoUpdater.quitAndInstall(),
        quitBegins: (waitMs) =>
          new Promise<boolean>((resolve) => {
            const began = () => {
              clearTimeout(timer);
              resolve(true);
            };
            const timer = setTimeout(() => {
              app.removeListener("before-quit", began);
              resolve(false);
            }, waitMs);
            app.once("before-quit", began);
          }),
        undo: undoInstall,
      }),
  };
}
