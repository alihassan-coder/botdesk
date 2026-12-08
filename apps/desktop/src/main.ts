/*
 * The BotDesk desktop app (ADR 0031): a window onto the team's own BotDesk server. The window
 * shows the server's web app as it is; this process adds what a browser tab can't: approval
 * notifications, the waiting count on the taskbar or Dock, a tray icon, start at login, and a
 * remembered window. It holds no bots and no organization data.
 */
import { app, BrowserWindow, net, Notification, screen, session, type Tray } from "electron";
import { autoUpdater } from "electron-updater";
import { join, resolve } from "node:path";
import { listenToBridge } from "./bridge";
import { listenToConnectScreen, openConnectWindow } from "./connect-window";
import { setAppMenu } from "./menu";
import { isSameOrigin, parseServerAddress, type Notice } from "./rules";
import { guardPermissions, hardenAllWebContents, keepOnServer } from "./safety";
import { checkServer } from "./server-check";
import { loadSettings, saveSettings, type Settings } from "./settings";
import { createTray } from "./tray";
import { showWaitingCount } from "./waiting-count";

const APP_ID = "dev.botdesk.desktop";
/** In development the app opens the web app's dev server. */
const DEV_SERVER = "http://localhost:3000";
/** What the connect screen suggests in an installed app: the live BotDesk server. */
const SUGGESTED_SERVER = "https://botdesk-app.vercel.app";
/** The window's storage on disk, so the session cookie survives restarts (one Session per device). */
const PARTITION = "persist:botdesk";
/** Where the app opens on the server: the app's home, or sign-in first when signed out. */
const START_PATH = "/home";
const RETRY_OFFLINE_MS = 15_000;
const UPDATE_EVERY_MS = 6 * 60 * 60 * 1000;

// Tests (and anyone who wants a separate profile) can choose the data folder.
if (process.env.BOTDESK_USER_DATA) app.setPath("userData", resolve(process.env.BOTDESK_USER_DATA));

const assets = join(app.getAppPath(), "assets");
const settingsFile = join(app.getPath("userData"), "settings.json");
const settings: Settings = loadSettings(settingsFile);
const save = () => saveSettings(settingsFile, settings);

let serverOrigin: string | null = null;
let mainWindow: BrowserWindow | null = null;
let tray: Tray | null = null;
let quitting = false;
let offlineRetry: NodeJS.Timeout | null = null;
/** Notifications on screen, kept so they aren't garbage-collected before they're clicked. */
const notices = new Set<Notification>();

if (!app.requestSingleInstanceLock()) {
  app.quit(); // BotDesk is already running: it shows its window (second-instance below)
} else {
  app.on("second-instance", () => showMainWindow());
  app.on("activate", () => showMainWindow()); // macOS: the Dock icon was clicked
  app.on("before-quit", () => {
    quitting = true;
  });
  // The window hides to the tray instead of closing, so "all closed" means BotDesk is quitting.
  app.on("window-all-closed", () => {
    if (quitting || !serverOrigin) app.quit();
  });
  app.whenReady().then(start, (error) => {
    console.error("[botdesk] Couldn't start:", error);
    app.exit(1);
  });
}

function start(): void {
  app.setAppUserModelId(app.isPackaged ? APP_ID : process.execPath); // Windows: notifications carry BotDesk's name
  hardenAllWebContents();
  guardPermissions(session.fromPartition(PARTITION), () => serverOrigin);
  listenToBridge({ window: () => mainWindow, serverOrigin: () => serverOrigin, notify: showNotice, setWaitingCount });
  listenToConnectScreen({
    current: () => ({ address: serverOrigin ?? settings.serverUrl ?? SUGGESTED_SERVER, changing: serverOrigin !== null }),
    check: (origin) => checkServer(origin, (url, init) => net.fetch(url, init)),
    connected: connectTo,
  });
  setAppMenu({ changeServer, quit });
  tray = createTray(assets, {
    open: () => showMainWindow(),
    changeServer,
    quit,
    startAtLogin: process.platform === "linux" ? null : startsAtLogin,
    setStartAtLogin,
  });

  serverOrigin = startingServer();
  if (serverOrigin) openMainWindow({ show: !openedAtLogin() });
  else changeServer();
  checkForUpdates();
}

/** The server to open: BOTDESK_SERVER_URL, else the saved one, else the dev server while developing. */
function startingServer(): string | null {
  for (const candidate of [process.env.BOTDESK_SERVER_URL, settings.serverUrl]) {
    if (!candidate) continue;
    const parsed = parseServerAddress(candidate);
    if (parsed.ok) return parsed.origin;
    console.warn(`[botdesk] Ignoring server address "${candidate}": ${parsed.error}`);
  }
  // BOTDESK_FORCE_CONNECT=1 behaves like an installed app on first launch: the connect screen.
  if (!app.isPackaged && process.env.BOTDESK_FORCE_CONNECT !== "1") return DEV_SERVER;
  return null;
}

/* ---------- The main window ---------- */

function openMainWindow({ show, url }: { show: boolean; url?: string }): BrowserWindow {
  if (mainWindow) {
    if (url) void loadServerPage(mainWindow, url);
    if (show) showMainWindow();
    return mainWindow;
  }
  const win = new BrowserWindow({
    ...windowBounds(),
    minWidth: 380,
    minHeight: 520,
    show: false,
    title: "BotDesk",
    icon: join(assets, "icon.png"),
    autoHideMenuBar: true,
    webPreferences: {
      preload: join(__dirname, "preload.js"),
      partition: PARTITION,
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webSecurity: true,
      // Keep checking for approvals at full speed while the window waits in the tray.
      backgroundThrottling: false,
      additionalArguments: [`--botdesk-version=${app.getVersion()}`],
    },
  });
  mainWindow = win;
  if (settings.bounds?.maximized) win.maximize();
  keepOnServer(win.webContents, () => serverOrigin);

  win.once("ready-to-show", () => {
    if (show) win.show();
  });
  // Windows is logging off or shutting down: let the window close, or the hide below would hold it up.
  win.on("session-end", () => {
    quitting = true;
  });
  win.on("close", (event) => {
    rememberBounds(win);
    if (quitting) return;
    event.preventDefault(); // closing keeps BotDesk in the tray, so notifications still arrive
    win.hide();
    showTrayTipOnce();
  });
  win.on("closed", () => {
    mainWindow = null;
  });
  let boundsTimer: NodeJS.Timeout | undefined;
  const rememberSoon = () => {
    clearTimeout(boundsTimer);
    boundsTimer = setTimeout(() => rememberBounds(win), 800);
  };
  win.on("resize", rememberSoon);
  win.on("move", rememberSoon);

  // A server that can't be reached gets a page that says so, and BotDesk keeps trying.
  win.webContents.on("did-fail-load", (_event, code, description, failedUrl, isMainFrame) => {
    if (!isMainFrame || code === -3 /* ABORTED: a newer navigation replaced it */ || !serverOrigin) return;
    if (!isSameOrigin(failedUrl, serverOrigin)) return;
    console.warn(`[botdesk] Couldn't load ${failedUrl}: ${description} (${code})`);
    void win.loadFile(join(__dirname, "static", "offline.html"), { query: { server: serverOrigin } });
    scheduleRetry(failedUrl);
    if (show && !win.isVisible()) win.show();
  });

  void loadServerPage(win, url ?? `${serverOrigin}${START_PATH}`);
  return win;
}

async function loadServerPage(win: BrowserWindow, url: string): Promise<void> {
  if (offlineRetry) clearTimeout(offlineRetry);
  offlineRetry = null;
  try {
    await win.loadURL(url);
  } catch {
    // did-fail-load above shows the offline page.
  }
}

function scheduleRetry(url: string): void {
  if (offlineRetry) clearTimeout(offlineRetry);
  offlineRetry = setTimeout(() => {
    offlineRetry = null;
    if (mainWindow && serverOrigin && isSameOrigin(url, serverOrigin)) void loadServerPage(mainWindow, url);
  }, RETRY_OFFLINE_MS);
}

function showMainWindow(): void {
  if (!serverOrigin) return changeServer();
  const win = mainWindow ?? openMainWindow({ show: false });
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

/** The saved size and place, if it still fits on a screen; else a comfortable size on the main screen. */
function windowBounds(): { width: number; height: number; x?: number; y?: number } {
  const area = screen.getPrimaryDisplay().workArea;
  const fallback = { width: Math.min(1280, Math.round(area.width * 0.9)), height: Math.min(840, Math.round(area.height * 0.9)) };
  const saved = settings.bounds;
  if (!saved) return fallback;
  const size = { width: Math.max(380, saved.width), height: Math.max(520, saved.height) };
  if (saved.x === undefined || saved.y === undefined) return size;
  const onScreen = screen.getDisplayMatching({ x: saved.x, y: saved.y, ...size }).workArea;
  const visible =
    saved.x < onScreen.x + onScreen.width - 80 && saved.x + size.width > onScreen.x + 80 && saved.y >= onScreen.y - 8 && saved.y < onScreen.y + onScreen.height - 80;
  return visible ? { ...size, x: saved.x, y: saved.y } : size;
}

function rememberBounds(win: BrowserWindow): void {
  if (win.isDestroyed() || win.isMinimized() || win.isFullScreen()) return;
  settings.bounds = { ...win.getNormalBounds(), maximized: win.isMaximized() };
  save();
}

function showTrayTipOnce(): void {
  if (settings.trayTipShown || process.platform === "darwin" || !Notification.isSupported()) return;
  settings.trayTipShown = true;
  save();
  new Notification({
    title: "BotDesk is still running",
    body: "It stays in the tray so approval notifications reach you. To quit, use Quit BotDesk in the tray icon's menu.",
    icon: join(assets, "icon.png"),
  }).show();
}

/* ---------- The server address ---------- */

function changeServer(): void {
  openConnectWindow({ assets, parent: mainWindow?.isVisible() ? mainWindow : null, onClosed: connectClosed });
}

/** The connect screen closed. On first launch, without a server there's nothing to show: quit. */
function connectClosed(): void {
  if (!serverOrigin && !quitting) quit();
}

function connectTo(origin: string): void {
  const changed = origin !== serverOrigin;
  serverOrigin = origin;
  settings.serverUrl = origin;
  save();
  if (changed) setWaitingCount(0);
  openMainWindow({ show: true, url: changed || !mainWindow ? `${origin}${START_PATH}` : undefined });
}

/* ---------- What the page asks for, through the bridge ---------- */

function setWaitingCount(count: number): void {
  showWaitingCount(count, mainWindow, tray, join(assets, "waiting.png"));
}

/** A notification; clicking it opens that page. Skipped while you're looking at BotDesk already. */
function showNotice(notice: Notice, origin: string): void {
  if (!Notification.isSupported()) return;
  if (mainWindow?.isVisible() && mainWindow.isFocused()) return;
  const shown = new Notification({ title: notice.title, body: notice.body, icon: join(assets, "icon.png") });
  notices.add(shown);
  shown.on("click", () => {
    notices.delete(shown);
    if (origin !== serverOrigin) return showMainWindow(); // the server changed meanwhile
    openMainWindow({ show: true, url: `${origin}${notice.path}` });
  });
  shown.on("close", () => notices.delete(shown));
  shown.show();
}

/* ---------- Start at login, quitting, updates ---------- */

// Windows starts BotDesk with --hidden at login, straight to the tray.
const LOGIN_ARGS = ["--hidden"];

/** Started by the system at login, so it goes to the tray. macOS ignores the arguments and says so itself. */
function openedAtLogin(): boolean {
  if (process.argv.includes("--hidden")) return true;
  return process.platform === "darwin" && app.getLoginItemSettings().wasOpenedAtLogin === true;
}

function startsAtLogin(): boolean {
  if (!app.isPackaged) return settings.startAtLogin === true;
  return app.getLoginItemSettings({ args: LOGIN_ARGS }).openAtLogin;
}

function setStartAtLogin(on: boolean): void {
  settings.startAtLogin = on;
  save();
  // While developing, the app is Electron itself: registering that would start a bare Electron at login.
  if (!app.isPackaged) return console.info("[botdesk] Start at login works in the installed app only.");
  app.setLoginItemSettings({ openAtLogin: on, args: LOGIN_ARGS });
}

function quit(): void {
  quitting = true;
  app.quit();
}

/** Installed apps update themselves from GitHub Releases. No release yet, or no network: logged, nothing else. */
function checkForUpdates(): void {
  if (!app.isPackaged) return;
  autoUpdater.on("error", (error) => console.warn("[botdesk] Update check failed:", error?.message ?? error));
  // A failed check is also reported as an "error" event, logged just above.
  const check = () => autoUpdater.checkForUpdatesAndNotify().catch(() => undefined);
  void check();
  setInterval(check, UPDATE_EVERY_MS).unref();
}
