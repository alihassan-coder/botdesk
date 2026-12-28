/*
 * The bridge (ADR 0031 §4): the only way from the BotDesk page to the desktop. The page gets
 * `window.botdesk` with these members and nothing else; no Node.js, no Electron objects. The main
 * process checks every message again (bridge.ts), so this file only shapes them.
 * It runs sandboxed, so it can require nothing but "electron" (channel names are spelled out here).
 */
import { contextBridge, ipcRenderer } from "electron";

const VERSION_ARG = "--botdesk-version=";
const version = process.argv.find((arg) => arg.startsWith(VERSION_ARG))?.slice(VERSION_ARG.length) ?? "";

/** Calls the main process; its refusals and errors become a rejected promise with a sentence. */
async function call(channel: string, input?: unknown): Promise<unknown> {
  const answer = (await ipcRenderer.invoke(channel, input)) as { ok?: unknown; value?: unknown; error?: unknown } | null;
  if (answer?.ok === true) return answer.value;
  throw new Error(typeof answer?.error === "string" ? answer.error : "BotDesk couldn't do that.");
}

/** Listens to a channel from the main process; only the data reaches the page, never the event. */
function listen(channel: string, listener: unknown): () => void {
  if (typeof listener !== "function") return () => undefined;
  const handler = (_event: unknown, payload: unknown) => (listener as (payload: unknown) => void)(payload);
  ipcRenderer.on(channel, handler);
  return () => {
    ipcRenderer.removeListener(channel, handler);
  };
}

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
    /** Local agents (ADR 0033): this computer's AI tools, linked to the member's account. */
    localAgents: Object.freeze({
      getState: () => call("botdesk:local-agents:get-state"),
      /** Checks the tools again. */
      detect: () => call("botdesk:local-agents:detect"),
      /** The token stays in the main process: the state never carries it back. */
      link: (input: { desktopId?: unknown; token?: unknown; apiOrigin?: unknown }) =>
        call("botdesk:local-agents:link", { desktopId: input?.desktopId, token: input?.token, apiOrigin: input?.apiOrigin }),
      /** Forgets the link on this computer; the page deletes the desktop on the server. */
      unlink: () => call("botdesk:local-agents:unlink"),
      /** The native folder picker; cancelling leaves the folder as it was. */
      chooseFolder: () => call("botdesk:local-agents:choose-folder"),
      openFolder: async () => {
        await call("botdesk:local-agents:open-folder");
      },
      /** Signs the bots' own browser out everywhere: closes it and takes away what it kept (ADR 0058). */
      forgetSites: () => call("botdesk:local-agents:forget-sites"),
      /** On this site its pages ask no more before they send something (ADR 0064). */
      stopAsking: (site: unknown) => call("botdesk:local-agents:stop-asking", site),
      onChange: (listener: unknown) => listen("botdesk:local-agents:state", listener),
    }),
    /** New versions of this app: what's new, the download, and restarting into it. */
    updates: Object.freeze({
      getState: () => call("botdesk:updates:get-state"),
      /** Checks now; also in the app menu as "Check for updates…". */
      check: () => call("botdesk:updates:check"),
      /** Restarts into the downloaded version; does nothing until one is ready. */
      install: async () => {
        await call("botdesk:updates:install");
      },
      onChange: (listener: unknown) => listen("botdesk:updates:state", listener),
    }),
  }),
);
