/*
 * The bridge (ADR 0031 §4): the only way from the BotDesk page to the desktop. The page gets
 * `window.botdesk` with these four members and nothing else; no Node.js, no Electron objects.
 * The main process checks every message again (bridge.ts), so this file only shapes them.
 * It runs sandboxed, so it can require nothing but "electron".
 */
import { contextBridge, ipcRenderer } from "electron";

const VERSION_ARG = "--botdesk-version=";
const version = process.argv.find((arg) => arg.startsWith(VERSION_ARG))?.slice(VERSION_ARG.length) ?? "";

contextBridge.exposeInMainWorld(
  "botdesk",
  Object.freeze({
    isDesktop: true,
    version,
    /** A notification; clicking it opens `path` on the server. */
    notify(notice: { title?: unknown; body?: unknown; path?: unknown }) {
      ipcRenderer.send("botdesk:notify", { title: notice?.title, body: notice?.body, path: notice?.path });
    },
    /** How many approvals wait: the taskbar or Dock badge and the tray tooltip. */
    setWaitingCount(count: unknown) {
      ipcRenderer.send("botdesk:waiting-count", count);
    },
  }),
);
