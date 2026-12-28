/*
 * Local agents in the app (ADR 0033): LocalAgents with Electron's native pieces plugged in: the
 * folder picker, opening a folder, a question over a bot's browser, safeStorage for the link, the computer's sleep, and
 * Chromium's network stack (which follows the system's proxy settings). The only file in local-agents/ that imports Electron.
 */
import { BrowserWindow, dialog, net, powerMonitor, powerSaveBlocker, safeStorage, screen, shell } from "electron";
import { homedir, hostname, tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { createAgentAdapters } from "./agents/registry";
import { ANSWERS, questionOf } from "./browser/again";
import { Browsers } from "./browser/browsers";
import type { AskAgain } from "./browser/holds";
import { LinkStore, type SecretBox } from "./link-store";
import { LocalAgents } from "./local-agents";
import { createAgentEnv } from "./process/agent-env";
import type { Fetch } from "./server-api";
import { FolderSettings } from "./settings-store";
import { BROWSERS_FOLDER } from "./tool-settings";

export { LinkError, LocalAgents } from "./local-agents";
export type { LocalAgentsState } from "./types";

export interface CreateOptions {
  userData: string;
  appVersion: string;
  /** The window a folder picker belongs to. */
  window: () => BrowserWindow | null;
  /** While developing only: search just these folders for the tools (BOTDESK_AGENTS_PATH). */
  agentsPath?: string;
}

/** Real OS-backed encryption only: Linux without a keyring falls back to "basic_text", which isn't. */
const secretBox: SecretBox = {
  isAvailable: async () => (await safeStorage.isAsyncEncryptionAvailable()) && !(process.platform === "linux" && safeStorage.getSelectedStorageBackend() === "basic_text"),
  encrypt: (text) => safeStorage.encryptStringAsync(text),
  decrypt: async (data) => {
    const opened = await safeStorage.decryptStringAsync(data);
    return { text: opened.result, reEncrypt: opened.shouldReEncrypt };
  },
};

const chromiumFetch: Fetch = (input, init) => net.fetch(input, init);

/** While a turn works the computer doesn't go to sleep by itself; its screen may turn off, and closing a laptop still puts it to sleep. */
function sleepBlocker(): (on: boolean) => void {
  let blocker: number | null = null;
  return (on) => {
    if (on) blocker ??= powerSaveBlocker.start("prevent-app-suspension");
    else if (blocker !== null) {
      powerSaveBlocker.stop(blocker);
      blocker = null;
    }
  };
}

/**
 * The bot's browser is another program's window, and BotDesk's own may be put away. So the question belongs to a window
 * nobody sees, which stands above all others in the middle of the browser's.
 */
const askAgain: AskAgain = async (question, gone) => {
  const { message, detail } = questionOf(question);
  const { x, y, width, height } = question.over ?? screen.getPrimaryDisplay().workArea;
  const size = { width: 460, height: 160 };
  const above = new BrowserWindow({
    ...size,
    x: Math.round(x + (width - size.width) / 2),
    y: Math.round(y + (height - size.height) / 3),
    show: false,
    frame: false,
    transparent: true,
    hasShadow: false,
    resizable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
  });
  try {
    above.show();
    const { response } = await dialog.showMessageBox(above, { type: "question", title: "BotDesk", message, detail, buttons: [...ANSWERS.buttons], defaultId: ANSWERS.no, cancelId: ANSWERS.no, noLink: true, signal: gone });
    return response === ANSWERS.yes;
  } finally {
    above.destroy();
  }
};

/** Call it once the app is ready: powerMonitor needs that. */
export function createLocalAgents({ userData, appVersion, window, agentsPath }: CreateOptions): LocalAgents {
  const platform = process.platform === "win32" || process.platform === "darwin" ? process.platform : "linux";
  const env = createAgentEnv({
    platform: process.platform,
    env: { ...process.env },
    home: homedir(),
    tmpDir: tmpdir(),
    appVersion,
    ...(agentsPath !== undefined ? { onlyFolders: agentsPath.split(delimiter).filter(Boolean) } : {}),
  });
  const localAgents = new LocalAgents({
    platform,
    appVersion,
    computerName: hostname(),
    env,
    adapters: createAgentAdapters(),
    links: new LinkStore(join(userData, "local-agents-link.json"), secretBox),
    folders: new FolderSettings(join(userData, "local-agents.json"), homedir()),
    browsers: new Browsers({ folder: join(userData, BROWSERS_FOLDER), asks: askAgain }),
    fetch: chromiumFetch,
    keepAwake: sleepBlocker(),
    async pickFolder(current) {
      const options: Electron.OpenDialogOptions = { title: "Where local agents work", defaultPath: current, properties: ["openDirectory", "createDirectory"] };
      const win = window();
      const picked = win ? await dialog.showOpenDialog(win, options) : await dialog.showOpenDialog(options);
      return picked.canceled ? null : (picked.filePaths[0] ?? null);
    },
    async openPath(path) {
      const error = await shell.openPath(path);
      if (error) console.warn("[botdesk] Couldn't open the folder:", error);
    },
  });
  powerMonitor.on("resume", () => localAgents.woke());
  return localAgents;
}
