/*
 * One tab of the bots' browser (ADR 0058): a BrowserDriver over Chrome's own protocol. The scripts that read a page
 * run in a world of their own there, so the page can't change what they do; it can change what's on it, which is why
 * `tools.ts` looks again right before anything is done.
 */
import { randomBytes } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import type { CdpEvent, Chrome } from "./chrome";
import { focusField, pickOption, QUIET, SNAPSHOT, type PageView } from "./page";
import { BrowserProblem, siteOf, type BrowserDriver } from "./tools";

/** Where pictures and downloads go, inside the bot's working folder. */
export const FROM_THE_WEB = "from-the-web";

const WORLD = "botdesk";
const LOAD_MS = 20_000;
const AFTER_ACTION_MS = 200;
const GONE = "The browser was closed. Open the page again with browser__open.";

const REASONS: [RegExp, string][] = [
  [/NAME_NOT_RESOLVED/, "That website couldn't be found. Check the address."],
  [/INTERNET_DISCONNECTED|NETWORK_CHANGED/, "This computer isn't on the internet right now."],
  [/CONNECTION_REFUSED|CONNECTION_TIMED_OUT|TIMED_OUT|ADDRESS_UNREACHABLE|CONNECTION_RESET/, "The website didn't answer."],
  [/CERT_|SSL_/, "The website's certificate isn't right, so the browser didn't open it. It may not be the real site."],
];

export interface TabOptions {
  /** The bot's working folder. */
  folder: string;
  /** False on a computer nobody sits at. */
  hasScreen: boolean;
}

export class Tab implements BrowserDriver {
  private session = "";
  private target = "";
  private frame = "";
  private world = 0;
  private url = "about:blank";
  private loading = false;
  private notes: string[] = [];
  /** A person said yes to something final: a question of the page itself gets a yes too. */
  private yes = false;
  private readonly before: { target: string; session: string }[] = [];
  private readonly off: () => void;

  private constructor(
    private readonly chrome: Chrome,
    private readonly options: TabOptions,
  ) {
    this.off = chrome.on((event) => this.heard(event));
  }

  static async open(chrome: Chrome, options: TabOptions): Promise<Tab> {
    const tab = new Tab(chrome, options);
    const { targetId } = await chrome.send("Target.createTarget", { url: "about:blank", background: true });
    await tab.goTo(String(targetId));
    return tab;
  }

  get closed(): boolean {
    return this.chrome.closed || !this.target;
  }

  async close(): Promise<void> {
    this.off();
    const targets = [this.target, ...this.before.map((each) => each.target)].filter(Boolean);
    this.target = "";
    await Promise.all(targets.map((targetId) => this.chrome.send("Target.closeTarget", { targetId }).catch(() => undefined)));
  }

  address(): string | null {
    return !this.closed && /^https?:/.test(this.url) ? this.url : null;
  }

  async open(url: string): Promise<PageView> {
    this.loading = true;
    const { errorText } = await this.send("Page.navigate", { url }, LOAD_MS).catch((error: Error) => {
      if (this.closed) throw new BrowserProblem(GONE);
      return { errorText: /no answer/.test(error.message) ? "TIMED_OUT" : error.message };
    });
    if (typeof errorText === "string" && errorText) {
      this.loading = false;
      // A download isn't a page: the one before is still there.
      if (/ERR_ABORTED/.test(errorText) && this.address()) return this.settled();
      const [, why] = REASONS.find(([pattern]) => pattern.test(errorText)) ?? [null, `The page couldn't be opened (${errorText.replace(/^net::/, "").slice(0, 80)}).`];
      throw new BrowserProblem(why);
    }
    return this.settled();
  }

  async view(): Promise<PageView> {
    const view = (await this.look(SNAPSHOT)) as PageView | null;
    if (!view) throw new BrowserProblem("The page can't be read. Open it again.");
    const notes = this.notes;
    this.notes = [];
    return notes.length > 0 ? { ...view, notes } : view;
  }

  async look(script: string): Promise<unknown> {
    // A page that goes on to another takes the scripts' world with it: made anew, and asked once more.
    for (let attempt = 1; ; attempt++) {
      try {
        if (!this.world) {
          const { executionContextId } = await this.send("Page.createIsolatedWorld", { frameId: this.frame, worldName: WORLD });
          this.world = Number(executionContextId);
        }
        const { result, exceptionDetails } = (await this.send("Runtime.evaluate", { expression: script, contextId: this.world, returnByValue: true, awaitPromise: true })) as { result?: { value?: unknown }; exceptionDetails?: { text?: string } };
        if (exceptionDetails) throw new Error(exceptionDetails.text ?? "The script failed.");
        return result?.value ?? null;
      } catch (error) {
        this.world = 0;
        if (this.closed) throw new BrowserProblem(GONE);
        if (attempt >= 4) throw error;
        await wait(AFTER_ACTION_MS);
      }
    }
  }

  async click(x: number, y: number, yes: boolean): Promise<void> {
    this.yes = yes;
    const at = { x, y, button: "left", clickCount: 1 };
    await this.send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y });
    await this.send("Input.dispatchMouseEvent", { type: "mousePressed", ...at });
    await this.send("Input.dispatchMouseEvent", { type: "mouseReleased", ...at });
  }

  async type(ref: number, text: string, enter: boolean): Promise<void> {
    this.yes = enter;
    const field = await this.look(focusField(ref, text));
    if (!field) throw new BrowserProblem(`Nothing can be typed into [${ref}].`);
    if (field === "ready") {
      if (text) await this.send("Input.insertText", { text });
      else await this.press("Delete", 46);
    }
    if (enter) await this.press("Enter", 13, "\r");
  }

  async pick(ref: number, option: string): Promise<string[] | null> {
    const { picked, options } = (await this.look(pickOption(ref, option))) as { picked: boolean; options: string[] };
    return picked ? null : options;
  }

  async back(): Promise<void> {
    const { currentIndex, entries } = (await this.send("Page.getNavigationHistory")) as { currentIndex: number; entries: { id: number; url: string }[] };
    const entry = entries[currentIndex - 1];
    if (entry && /^https?:/.test(entry.url)) return void (await this.send("Page.navigateToHistoryEntry", { entryId: entry.id }));
    if (this.before.length === 0) throw new BrowserProblem("There's no page before this one.");
    await this.leave(true);
  }

  /** Once it has loaded and stopped changing, or after a while anyway: some pages never stop. */
  async settled(): Promise<PageView> {
    await wait(AFTER_ACTION_MS);
    const until = Date.now() + LOAD_MS;
    do {
      while (this.loading && !this.closed && Date.now() < until) await wait(50);
      await this.look(QUIET);
    } while (this.loading && !this.closed && Date.now() < until);
    this.yes = false;
    return this.view();
  }

  async picture(): Promise<string> {
    const { data } = await this.send("Page.captureScreenshot", { format: "png" });
    await mkdir(join(this.options.folder, FROM_THE_WEB), { recursive: true });
    const name = `${siteOf(this.url).replace(/[^\w.-]/g, "_").slice(0, 60)}-${randomBytes(3).toString("hex")}.png`;
    await writeFile(join(this.options.folder, FROM_THE_WEB, name), Buffer.from(String(data), "base64"), { flag: "wx" });
    return `${FROM_THE_WEB}/${name}`;
  }

  async show(): Promise<void> {
    if (!this.options.hasScreen) throw new BrowserProblem("Nobody can see a window on this computer: it has no screen. Say in your reply what the person should do themself.");
    if (this.closed) throw new BrowserProblem("Open the page first with browser__open, then ask.");
    const { windowId } = await this.chrome.send("Browser.getWindowForTarget", { targetId: this.target });
    await this.chrome.send("Browser.setWindowBounds", { windowId, bounds: { windowState: "normal" } });
    await this.chrome.send("Target.activateTarget", { targetId: this.target });
    await this.send("Page.bringToFront");
  }

  /** Says something with the next page the agent reads. */
  tell(note: string): void {
    this.notes.push(note);
  }

  isShowing(frame: string): boolean {
    return this.frame === frame;
  }

  private send(method: string, params: Record<string, unknown> = {}, timeoutMs?: number): Promise<Record<string, unknown>> {
    if (this.closed) return Promise.reject(new BrowserProblem(GONE));
    return this.chrome.send(method, params, this.session, timeoutMs);
  }

  private async press(key: string, code: number, text = ""): Promise<void> {
    const event = { key, code: key, windowsVirtualKeyCode: code, nativeVirtualKeyCode: code };
    await this.send("Input.dispatchKeyEvent", { type: text ? "keyDown" : "rawKeyDown", ...event, ...(text ? { text } : {}) });
    await this.send("Input.dispatchKeyEvent", { type: "keyUp", ...event });
  }

  private async goTo(target: string): Promise<void> {
    const { sessionId } = await this.chrome.send("Target.attachToTarget", { targetId: target, flatten: true });
    const session = String(sessionId);
    this.target = target;
    this.session = session;
    this.world = 0;
    const { frameTree } = (await this.chrome.send("Page.getFrameTree", {}, session)) as { frameTree: { frame: { id: string; url: string } } };
    this.frame = frameTree.frame.id;
    this.url = frameTree.frame.url;
    await this.chrome.send("Page.enable", {}, session);
    // It works like a page someone looks at, though its window is behind others or put away.
    await this.chrome.send("Emulation.setFocusEmulationEnabled", { enabled: true }, session);
  }

  /** Back to the tab this one was opened from. */
  private async leave(close: boolean): Promise<void> {
    const left = this.target;
    const back = this.before.pop();
    this.target = "";
    if (close) await this.chrome.send("Target.closeTarget", { targetId: left }).catch(() => undefined);
    if (back) await this.goTo(back.target);
  }

  private heard({ method, params, sessionId }: CdpEvent): void {
    if (method === "Target.targetCreated") {
      const { targetInfo } = params as { targetInfo: { targetId: string; type: string; openerId?: string } };
      // A page that opens another in a new tab: that's where the agent goes on.
      if (targetInfo.type === "page" && targetInfo.openerId && targetInfo.openerId === this.target) {
        this.before.push({ target: this.target, session: this.session });
        this.loading = true;
        void this.goTo(targetInfo.targetId)
          .catch(() => undefined)
          .finally(() => (this.loading = false));
      }
      return;
    }
    if (method === "Target.targetDestroyed") {
      if (params.targetId === this.target) void this.leave(false).catch(() => undefined);
      return;
    }
    if (sessionId !== this.session) return;
    switch (method) {
      case "Page.frameStartedLoading":
        if (params.frameId === this.frame) this.loading = true;
        break;
      case "Page.frameStoppedLoading":
        if (params.frameId === this.frame) this.loading = false;
        break;
      case "Page.frameNavigated": {
        const { frame } = params as { frame: { id: string; parentId?: string; url: string } };
        if (frame.parentId) break;
        this.frame = frame.id;
        this.url = frame.url;
        this.world = 0;
        break;
      }
      case "Page.navigatedWithinDocument":
        if (params.frameId === this.frame) this.url = String(params.url);
        break;
      case "Page.javascriptDialogOpening":
        this.answer(String(params.type), String(params.message));
        break;
    }
  }

  /** "Are you sure?" gets a yes only when a person said yes to what brought it up. */
  private answer(type: string, message: string): void {
    const accept = type === "alert" || type === "beforeunload" || (type === "confirm" && this.yes);
    void this.send("Page.handleJavaScriptDialog", { accept }).catch(() => undefined);
    const said = message.replace(/\s+/g, " ").trim().slice(0, 300);
    if (type === "alert") this.notes.push(`The page said: "${said}"`);
    else if (type !== "beforeunload") this.notes.push(`The page asked: "${said}" It got ${accept ? "a yes" : "a no. If it should be a yes, do the same again with final true, so that a person can agree"}.`);
  }
}

const wait = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));
