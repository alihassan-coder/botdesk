/*
 * For the "Connect to your BotDesk" screen only (static/connect.html). The check happens in the
 * main process: a page loaded from a file can't ask other sites, and the main process must trust
 * nothing the screen says anyway.
 */
import { contextBridge, ipcRenderer } from "electron";

contextBridge.exposeInMainWorld(
  "botdeskConnect",
  Object.freeze({
    /** The address to prefill: the saved one, else the suggested one. */
    start: (): Promise<{ address: string; changing: boolean }> => ipcRenderer.invoke("connect:start"),
    /** Checks the address; on success the app opens it and this screen closes. */
    connect: (address: string): Promise<{ ok: boolean; error?: string }> => ipcRenderer.invoke("connect:submit", String(address)),
    cancel: (): void => ipcRenderer.send("connect:cancel"),
  }),
);
