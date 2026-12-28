/*
 * The bots' browsers on this computer (ADR 0058): one for each bot, with a profile of its own, and one tab for each
 * chat it works in. Started when a bot first opens a page. It stays open for a while after the last use, so that the
 * bot's next message finds the page as it was, and for longer when a person was asked to do something in it.
 */
import { existsSync, readdirSync } from "node:fs";
import { mkdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { keepCopy, sizeOf } from "../file-tools";
import { Chrome, findBrowser, hasScreen } from "./chrome";
import { BrowserProblem, type AskToBrowse, type BrowserDriver, type Reach } from "./driver";
import type { AskAgain } from "./again";
import { Holds } from "./holds";
import { Matters, MATTERS_FILE } from "./matters";
import { siteOf } from "./page";
import { browse } from "./tools";
import { FROM_THE_WEB, Tab } from "./window";
import type { BotToolResult } from "../types";

const IDLE_MS = 10 * 60_000;
/** While a person was asked something: to do it in the window, or to say yes to what the bot wants to do on the page. */
const WAITING_IDLE_MS = 60 * 60_000;
const MAX_DOWNLOAD = 100 * 1024 * 1024;
/** The file beside the profiles that says whose they are. */
const WHOSE = "whose.json";

export interface BrowsersOptions {
  /** Where the profiles are kept: the app's own data, never a bot's working folder. */
  folder: string;
  program?: () => string | null;
  hasScreen?: boolean;
  /** Without a window, for tests; also where there's no screen. */
  headless?: boolean;
  idleMs?: number;
  /** In bytes. */
  maxDownload?: number;
  /** Asks the person over the window about something they said no to before. */
  asks?: AskAgain;
  /** Takes away a folder with all that's in it. */
  remove?: (folder: string) => Promise<void>;
}

export interface Place {
  botId: string;
  threadId: string;
  /** The bot's working folder. */
  folder: string;
  /** The turn it's for: what the bot fills in belongs to one. */
  turnId?: string;
}

interface Download {
  name: string;
  /** The site it's from. */
  site: string;
  place: { tab: Tab; folder: string };
  /** It was stopped, and the bot knows. */
  stopped: boolean;
}

interface Open {
  chrome: Chrome;
  holds: Holds;
  tabs: Map<string, { tab: Tab; folder: string }>;
  downloads: Map<string, Download>;
  idle: NodeJS.Timeout | undefined;
  /** Calls being made now. */
  busy: number;
  /** A person was asked something, and the bot goes on once they did it or answered. */
  waits: boolean;
}

export class Browsers {
  private readonly open = new Map<string, Promise<Open>>();
  /** What's open in those that run, by the name of their folder. */
  private readonly matters = new Map<string, Matters>();
  /** One thing at a time in each tab. */
  private readonly turns = new Map<string, Promise<unknown>>();
  private readonly screen: boolean;
  /** The linked computer these browsers belong to; one is one person's. */
  private owner: string | null = null;
  /** Clearing what someone else left, one after another. */
  private clearing: Promise<unknown> = Promise.resolve();

  constructor(private readonly options: BrowsersOptions) {
    this.screen = options.hasScreen ?? hasScreen();
  }

  /**
   * Whose sign-ins these are from now on: this linked computer's, or nobody's. What's there of anyone else is taken
   * away; when that fails, again before the next browser opens. Never rejects.
   */
  async belongTo(desktopId: string | null): Promise<void> {
    if (desktopId !== this.owner) await this.closeAll();
    this.owner = desktopId;
    await this.onlyMine().catch((error: unknown) => console.warn("[botdesk] The bots' browser couldn't be cleared:", error));
  }

  /** Beside the profiles stands whose they are. Without that, or with another name, they're cleared. `use`: there will be some now. */
  private onlyMine(use = false): Promise<void> {
    return this.inLine(async () => {
      const [note, mine] = [join(this.options.folder, WHOSE), JSON.stringify({ desktopId: this.owner })];
      if (this.kept() && (await readFile(note, "utf8").catch(() => null)) !== mine) await this.clear();
      if (!use) return;
      await mkdir(this.options.folder, { recursive: true });
      await writeFile(note, mine);
    });
  }

  /** A browser that wants to start meanwhile waits for it. */
  private inLine(clears: () => Promise<void>): Promise<void> {
    const cleared = this.clearing.then(clears);
    this.clearing = cleared.catch(() => undefined);
    return cleared;
  }

  /** The note goes first: if the rest can't go now, it's nobody's until it can. */
  private async clear(): Promise<void> {
    await rm(join(this.options.folder, WHOSE), { force: true });
    // Chrome lets go of its files a moment after it ended.
    const remove = this.options.remove ?? ((folder) => rm(folder, { recursive: true, force: true, maxRetries: 20, retryDelay: 150 }));
    await remove(this.options.folder);
  }

  /** There's a browser on this computer to use. */
  available(): boolean {
    return this.program() !== null;
  }

  /**
   * Makes one call of a browser tool, after the calls before it in this tab. Never rejects. The next one waits for it,
   * so `ask` has to answer: "later" when the turn ends before a person did.
   */
  call(place: Place, ask: AskToBrowse, name: string, args: Record<string, unknown>): Promise<BotToolResult> {
    const key = `${place.botId}\n${place.threadId}`;
    const before = this.turns.get(key) ?? Promise.resolve();
    const mine = before.then(async () => {
      const driver = await this.driver(place);
      let later = false;
      const asking: AskToBrowse = async (question, dropped) => {
        const answer = await ask(question, dropped);
        later ||= answer.later === true;
        return answer;
      };
      try {
        return await browse(driver, asking, name, args);
      } finally {
        driver.done(later);
      }
    });
    this.turns.set(key, mine.catch(() => undefined));
    return mine;
  }

  /** A bot has used a browser here, so there may be sign-ins to forget. */
  kept(): boolean {
    return existsSync(this.options.folder);
  }

  /** The sites that ask before they send anything (ADR 0064), in any bot's browser: from what it goes by, or what it wrote down. */
  asksOn(): string[] {
    return [...new Set(this.allMatters().flatMap(({ sites }) => sites))].sort();
  }

  /** The person doesn't want to be asked there any more. */
  stopsAsking(site: string): void {
    for (const each of this.allMatters()) if (each.sites.includes(site)) each.stopsAsking(site);
  }

  private allMatters(): Matters[] {
    if (!this.kept()) return [];
    const { folder } = this.options;
    return readdirSync(folder, { withFileTypes: true }).filter((each) => each.isDirectory()).map(({ name }) => this.matters.get(name) ?? new Matters(join(folder, name, MATTERS_FILE)));
  }

  /** Closes the browsers and takes away all they kept: sign-ins, history, cookies. */
  async forget(): Promise<void> {
    await this.closeAll();
    await this.inLine(() => this.clear());
  }

  async closeAll(): Promise<void> {
    const all = [...this.open.values()];
    this.open.clear();
    await Promise.all(all.map((opening) => opening.then((open) => this.shut(open), () => undefined)));
  }

  /** The tab of this chat, as what `browse` drives: opened with its first page. */
  private async driver(place: Place): Promise<BrowserDriver & { done(later: boolean): void }> {
    let open = await this.running(place.botId);
    if (open) this.touch(open, 1);
    const tab = () => open?.tabs.get(place.threadId)?.tab;
    const there = () => {
      const now = tab();
      if (!now || now.closed) throw new BrowserProblem("The browser was closed. Open the page again with browser__open.");
      return now;
    };
    let agreed: Reach | null = null;
    tab()?.begins(place.turnId ?? "");
    return {
      place: () => tab()?.place() ?? null,
      keepTo: (reach) => {
        tab()?.keepTo(reach);
        agreed = reach;
      },
      open: async (url, isNew, asks) => {
        if (!open) {
          open = await this.start(place.botId);
          this.touch(open, 1);
        }
        if (!tab() || tab()!.closed) {
          open.tabs.set(place.threadId, { tab: await Tab.open(open.chrome, { folder: place.folder, hasScreen: this.screen, holds: open.holds }), folder: place.folder });
          there().begins(place.turnId ?? "");
        }
        if (agreed) there().keepTo(agreed);
        return there().open(url, isNew, asks);
      },
      taken: () => tab()?.taken() ?? "",
      waits: () => there().waits(),
      get left() {
        return tab()?.left ?? null;
      },
      get isLate() {
        return tab()?.isLate ?? false;
      },
      get givenUp() {
        return tab()?.givenUp ?? 0;
      },
      get files() {
        return tab()?.files ?? [];
      },
      answers: (yes) => there().answers(yes),
      drops: () => tab()?.drops(),
      hides: (text) => tab()?.hides(text) ?? text,
      tell: (note) => tab()?.tell(note),
      before: () => there().before(),
      follow: (url, from) => there().follow(url, from),
      view: () => there().view(),
      list: () => there().list(),
      inspect: (ref) => there().inspect(ref),
      notice: (ref) => there().notice(ref),
      click: (what, press) => there().click(what, press),
      type: (what, text, enter) => there().type(what, text, enter),
      pick: (what, option, press) => there().pick(what, option, press),
      rests: () => there().rests(),
      leadsInside: (url) => there().leadsInside(url),
      back: () => there().back(),
      picture: () => there().picture(),
      show: async () => {
        if (!tab()) throw new BrowserProblem("Open the page first with browser__open, then ask.");
        await there().show();
        open!.waits = true;
      },
      done: (later) => {
        if (!open) return;
        if (later) open.waits = true;
        this.touch(open, -1);
      },
    };
  }

  private async running(botId: string): Promise<Open | null> {
    const open = await this.open.get(botId)?.catch(() => null);
    return open && !open.chrome.closed ? open : null;
  }

  private start(botId: string): Promise<Open> {
    const program = this.program();
    if (!program) return Promise.reject(new BrowserProblem("There's no Chrome, Edge or Chromium on this computer. The person can install one."));
    const opening = this.launch(program, botId).catch((error: unknown): never => {
      if (this.open.get(botId) === opening) this.open.delete(botId);
      if (error instanceof BrowserProblem) throw error;
      throw new BrowserProblem("The browser on this computer couldn't be started. It may still be closing: try again in a moment.");
    });
    this.open.set(botId, opening);
    return opening;
  }

  private async launch(program: string, botId: string): Promise<Open> {
    await this.onlyMine(true).catch((): never => {
      throw new BrowserProblem("The sign-ins that were to be forgotten on this computer couldn't be cleared yet, so the browser stays closed. The person can close its windows or restart the computer, then try again.");
    });
    const name = botId.replace(/[^\w-]/g, "_");
    const home = join(this.options.folder, name);
    const downloads = join(home, "BotDesk downloads");
    await rm(downloads, { recursive: true, force: true });
    const chrome = await Chrome.start(program, home, { headless: this.options.headless ?? !this.screen });
    const holds = new Holds(chrome, join(home, MATTERS_FILE), this.screen ? (this.options.asks ?? null) : null);
    this.matters.set(name, holds.matters);
    const open: Open = { chrome, holds, tabs: new Map(), downloads: new Map(), idle: undefined, busy: 0, waits: false };
    chrome.on(({ method, params }) => {
      if (method === "Browser.downloadWillBegin") this.downloads(open, String(params.guid), String(params.frameId), String(params.suggestedFilename), String(params.url));
      else if (method === "Browser.downloadProgress") {
        if (params.state !== "inProgress") void this.downloaded(open, downloads, String(params.guid), params.state === "completed");
        else if (Math.max(Number(params.totalBytes), Number(params.receivedBytes)) > this.maxDownload) this.stop(open, String(params.guid), (name) => `The file "${name}" is more than is kept here (${sizeOf(this.maxDownload)}), so the download was stopped.`);
      } else if (method === "closed") {
        clearTimeout(open.idle);
        if (this.matters.get(name) === holds.matters) this.matters.delete(name);
      }
    });
    // Under a name of Chrome's own first: what the site calls a file doesn't decide where it lands.
    await chrome.send("Browser.setDownloadBehavior", { behavior: "allowAndName", downloadPath: downloads, eventsEnabled: true });
    return open;
  }

  /** A page gives a file. It's taken when the bot just did something for it, and not because the page wants to. */
  private downloads(open: Open, guid: string, frame: string, suggested: string, url: string): void {
    const from = open.chrome.tabWith(frame);
    const place = [...open.tabs.values()].find(({ tab }) => tab.isShowing(from));
    if (!place) return void open.chrome.send("Browser.cancelDownload", { guid }).catch(() => undefined);
    open.downloads.set(guid, { name: suggested.slice(0, 100), site: siteOf(url.replace(/^blob:/, "")) || siteOf(place.tab.place()?.address ?? ""), place, stopped: false });
    if (!place.tab.takesFile(from)) this.stop(open, guid, (name) => `The page wanted to save a file, "${name}", by itself, so it wasn't downloaded. If you need it, use the page's link or button for it.`);
  }

  private stop(open: Open, guid: string, why: (name: string) => string): void {
    const about = open.downloads.get(guid);
    if (!about || about.stopped) return;
    about.stopped = true;
    about.place.tab.tell(why(about.name));
    void open.chrome.send("Browser.cancelDownload", { guid }).catch(() => undefined);
  }

  /** A file a page gave is here. Before it's kept in the bot's working folder it's asked about, so its tab hears of it. */
  private async downloaded(open: Open, downloads: string, guid: string, whole: boolean): Promise<void> {
    const about = open.downloads.get(guid);
    open.downloads.delete(guid);
    const from = join(downloads, guid);
    const drop = () => rm(from, { force: true }).catch(() => undefined);
    if (!about || about.stopped) return drop();
    const { name, place } = about;
    const size = whole ? await stat(from).then(({ size }) => size, () => -1) : -1;
    if (size < 0 || size > this.maxDownload) {
      place.tab.tell(size < 0 ? `The file "${name}" couldn't be downloaded.` : `The file "${name}" is ${sizeOf(size)}, more than is kept here (${sizeOf(this.maxDownload)}).`);
      return drop();
    }
    place.tab.files.push({
      name,
      size: sizeOf(size),
      site: about.site,
      drop,
      keep: async () => {
        try {
          const kept = await keepCopy(place.folder, FROM_THE_WEB, name, await readFile(from));
          // Windows asks before it opens a file with this mark; Chrome's own was on the first copy.
          if (process.platform === "win32") await writeFile(`${join(place.folder, kept)}:Zone.Identifier`, "[ZoneTransfer]\r\nZoneId=3\r\n").catch(() => undefined);
          return kept;
        } catch {
          throw new BrowserProblem("A file was downloaded, but it couldn't be saved in the folder you work in.");
        } finally {
          await drop();
        }
      },
    });
  }

  private get maxDownload(): number {
    return this.options.maxDownload ?? MAX_DOWNLOAD;
  }

  /** A call begins (1) or ended (-1): the browser closes some time after the last one. */
  private touch(open: Open, by: 1 | -1): void {
    clearTimeout(open.idle);
    open.busy += by;
    if (by === 1) open.waits = false; // the bot goes on: whoever was asked has answered
    if (open.busy > 0 || open.chrome.closed) return;
    open.idle = setTimeout(() => void this.shut(open), open.waits ? WAITING_IDLE_MS : (this.options.idleMs ?? IDLE_MS));
    open.idle.unref?.();
  }

  private async shut(open: Open): Promise<void> {
    clearTimeout(open.idle);
    await open.chrome.close();
  }

  private program(): string | null {
    return (this.options.program ?? findBrowser)();
  }
}
