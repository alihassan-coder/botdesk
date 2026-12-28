import { ipcMain, type BrowserWindow, type IpcMainEvent, type IpcMainInvokeEvent } from "electron";
import { LinkError, type LocalAgents } from "./local-agents";
import { isSameOrigin, parseNotice, parseWaitingCount, trustedOrigin, type Notice } from "./rules";
import type { Updates } from "./updates";

interface BridgeOptions {
  window: () => BrowserWindow | null;
  serverOrigin: () => string | null;
  notify: (notice: Notice, origin: string) => void;
  setWaitingCount: (count: number) => void;
  localAgents: LocalAgents;
  updates: Updates;
}

/** What an invoke from the page gets back; preload.ts turns `ok: false` into a rejected promise. */
type Answer = { ok: true; value: unknown } | { ok: false; error: string };

/** The bridge's channels for local agents (preload.ts spells the same names: it can't import). */
export const LOCAL_AGENTS = {
  getState: "botdesk:local-agents:get-state",
  detect: "botdesk:local-agents:detect",
  link: "botdesk:local-agents:link",
  unlink: "botdesk:local-agents:unlink",
  chooseFolder: "botdesk:local-agents:choose-folder",
  openFolder: "botdesk:local-agents:open-folder",
  forgetSites: "botdesk:local-agents:forget-sites",
  stopAsking: "botdesk:local-agents:stop-asking",
  /** Main → page: the state changed. */
  state: "botdesk:local-agents:state",
} as const;

/** The bridge's channels for new versions of the app. */
export const UPDATES = {
  getState: "botdesk:updates:get-state",
  check: "botdesk:updates:check",
  install: "botdesk:updates:install",
  /** Main → page: the state changed. */
  state: "botdesk:updates:state",
} as const;

/**
 * The main process's side of the bridge (preload.ts). A message counts only if it comes from the
 * main window's top page while that page is on the server, and holds exactly what the message
 * allows (rules.ts). Messages sent one way are dropped without an answer; invokes answer a refusal.
 */
export function listenToBridge({ window, serverOrigin, notify, setWaitingCount, localAgents, updates }: BridgeOptions): void {
  const originOf = (event: IpcMainEvent | IpcMainInvokeEvent) => trustedOrigin(event, window(), serverOrigin());

  ipcMain.on("botdesk:notify", (event, payload: unknown) => {
    const origin = originOf(event);
    const notice = origin ? parseNotice(payload, origin) : null;
    if (origin && notice) notify(notice, origin);
  });

  ipcMain.on("botdesk:waiting-count", (event, payload: unknown) => {
    const count = originOf(event) ? parseWaitingCount(payload) : null;
    if (count !== null) setWaitingCount(count);
  });

  const handle = (channel: string, run: (input: unknown, origin: string) => unknown) => {
    ipcMain.handle(channel, async (event, input: unknown): Promise<Answer> => {
      const origin = originOf(event);
      if (!origin) return { ok: false, error: "Only BotDesk's own pages can use this." };
      try {
        return { ok: true, value: (await run(input, origin)) ?? null };
      } catch (error) {
        if (!(error instanceof LinkError)) console.error(`[botdesk] ${channel} failed:`, error);
        return { ok: false, error: error instanceof LinkError ? error.message : "Something went wrong on this computer." };
      }
    });
  };

  handle(LOCAL_AGENTS.getState, () => localAgents.stateForPage());
  handle(LOCAL_AGENTS.detect, () => localAgents.detect());
  handle(LOCAL_AGENTS.link, (input, origin) => localAgents.linkTo(input, origin));
  handle(LOCAL_AGENTS.unlink, () => localAgents.unlink());
  handle(LOCAL_AGENTS.chooseFolder, () => localAgents.chooseFolder());
  handle(LOCAL_AGENTS.openFolder, async () => {
    await localAgents.openFolder();
  });

  handle(LOCAL_AGENTS.forgetSites, () => localAgents.forgetSites());
  handle(LOCAL_AGENTS.stopAsking, (site) => localAgents.stopAsking(site));

  handle(UPDATES.getState, () => updates.state());
  handle(UPDATES.check, () => updates.check());
  handle(UPDATES.install, async () => {
    await updates.install();
  });

  /** Changes go to the main window only while it shows the server's pages. */
  const sendToPage = (channel: string, payload: unknown) => {
    const win = window();
    const origin = serverOrigin();
    if (!win || win.isDestroyed() || !origin || !isSameOrigin(win.webContents.getURL(), origin)) return;
    win.webContents.send(channel, payload);
  };
  localAgents.onChange((state) => sendToPage(LOCAL_AGENTS.state, state));
  updates.onChange((state) => sendToPage(UPDATES.state, state));
}
