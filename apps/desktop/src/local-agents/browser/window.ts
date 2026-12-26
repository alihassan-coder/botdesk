/*
 * One tab of the bots' browser (ADR 0058): a BrowserDriver over Chrome's own protocol. The scripts that read a page
 * run in a world of their own there, so the page can't change what they do; it can change what's on it, which is why
 * everything is looked at again right before it's done.
 *
 * Two things a page can't get around, because they happen outside it:
 * - while something is pressed or typed, no request for another page leaves the browser, so that what was agreed to on
 *   this page can't land on the next one;
 * - every request for a page is held against what the step may lead to (`Reach`): never into the person's own network
 *   by itself, and to another site only when a person agreed to the step.
 */
import { randomBytes } from "node:crypto";
import { lookup } from "node:dns/promises";
import { keepCopy } from "../file-tools";
import type { CdpEvent, Chrome, NewTab } from "./chrome";
import { isInside, isSameSite, isSearchBox, isWebAddress, samePlace, siteOf, ticking, understood, type Around, type Found, type Inspected, type Listed, type Notice, type PageView, type Place } from "./page";
import { arm, boxes, DISARM, focusField, inspect, isFocused, pickOption, QUIET, SNAPSHOT, surroundings, UNDO } from "./scripts";
import { onlyReads, savesConsent, type Sending } from "./steps";
import { addressSoundsFinal, addsNothing, soundsLikeCookies } from "./words";
import { BrowserProblem, mayBeDone, NothingDone, type BrowserDriver, type Reach, type Unasked } from "./driver";

/** Where pictures and downloads go, inside the bot's working folder. */
export const FROM_THE_WEB = "from-the-web";

const WORLD = "botdesk";
const LOAD_MS = 20_000;
const AFTER_ACTION_MS = 200;
/** How long a new tab may take to begin loading something. */
const BEGIN_MS = 300;
const PICTURE_MS = 2_500;
/** Long enough to see a clock go on. */
const TICK_MS = 1_100;
/** How long after a step that isn't final the page may not send anything for it: some save a while after a change. */
const HUSH_MS = 5_000;
/** How long after something was done a file can still come of it, and how many. */
const FILE_MS = 60_000;
const MAX_FILES = 20;
const GONE = "The browser was closed. Open the page again with browser__open.";
const CHANGED = "The page changed meanwhile, so nothing was done. Read it again.";

const REASONS: [RegExp, string][] = [
  [/NAME_NOT_RESOLVED|DNS_PROBE/, "That website couldn't be found. Check the address."],
  [/INTERNET_DISCONNECTED|NETWORK_CHANGED/, "This computer isn't on the internet right now."],
  [/CONNECTION_REFUSED|CONNECTION_TIMED_OUT|TIMED_OUT|ADDRESS_UNREACHABLE|CONNECTION_RESET/, "The website didn't answer."],
  [/BLOCKED_BY_CLIENT/, "The website isn't encrypted (its address starts with http://), so the browser didn't open it. The person can open it in the window themself."],
  [/CERT_|SSL_/, "The website's certificate isn't right, so the browser didn't open it. It may not be the real site."],
];

export interface TabOptions {
  /** The bot's working folder. */
  folder: string;
  /** False on a computer nobody sits at. */
  hasScreen: boolean;
  /** Where a name leads: its numbers. */
  lookup?: (host: string) => Promise<string[]>;
}

/** One tab of the browser as it is now: the bot's own, or one a page of it opened. */
interface Sheet {
  readonly target: string;
  readonly session: string;
  frame: string;
  /** The frames in its page. */
  readonly inside: Set<string>;
  /** The browser's own mark for the document that's in it. */
  document: string;
  url: string;
  /** Where the scripts run; 0: to be made. */
  world: number;
  loading: boolean;
  /** It has begun to load something, ever. */
  began: boolean;
  /** Set when the page couldn't be reached, and Chrome shows its own instead. */
  unreachable: boolean;
  /** The addresses asked for lately, by request: which one led to the next. */
  readonly led: Map<string, string>;
}

/** What the bot filled in somewhere, kept until it was sent: a later page may only say "Confirm". */
interface Entered {
  site: string;
  label: string;
  value: string;
  document: string;
  mark: number;
  /** It was on the card of a final step that was done. */
  isSent: boolean;
}

/** After a step that isn't final: what it may send, and what it's known by when it sends more than that. */
interface Hush {
  until: number;
  /** Also what a page sends without going anywhere, as when a dropdown is picked. Else only a form. */
  every: boolean;
  /** It was a choice in a cookie notice: the page may save that. */
  isConsent: boolean;
  key: string;
  mark: number;
  /** What the bot hears once something was kept back. */
  told: string;
}

/** What a page asks for while something is done on it waits here. Until it's let go, the page answers nothing. */
interface Held {
  readonly go: (() => void)[];
  /** Told with the first one: the page wants to leave. */
  leaves(): void;
}

/** What's done on one page, while it can't go on to another. */
interface Steady {
  /** Runs a script that only looks. */
  look(script: string): Promise<unknown>;
  /** Runs one that does it. No answer: the page wanted to leave for it. */
  does(script: string): Promise<unknown>;
  /** From here on, what goes wrong went wrong while it was done. */
  begins(): void;
  /** Once the page wants to leave. */
  readonly left: Promise<undefined>;
  send(method: string, params: Record<string, unknown>): Promise<unknown>;
}

/** A request for a page, before it goes out. */
interface Asked {
  requestId: string;
  url: string;
  /** The address that led there: the page it was asked from, or the one that sent it on. "" when nobody says. */
  by: string;
  isRedirect: boolean;
}

export class Tab implements BrowserDriver {
  /** The last one is where the bot is; the ones before it opened the next. */
  private readonly sheets: Sheet[] = [];
  private notes: string[] = [];
  /** What was just done was final and allowed: all that its card said. A question of the page that says no more gets a yes too. */
  private yes = "";
  private reach: Reach = { sites: [], elsewhere: false, address: "", isFinal: false };
  /** The person has the window: they go where they like in it, until the bot goes on. The page doesn't (`refuses`). */
  private persons = false;
  /** Where the last step would have led, and why it didn't. */
  private stopped = "";
  /** What was done last that a file can come of. */
  private acted = { at: 0, document: "", by: "press" as "address" | "press", files: 0 };
  /** Requests for another page, held back while something is pressed or typed. */
  private held: Held | null = null;
  /** What the bot filled in, on each site, the oldest first. */
  private entered: Entered[] = [];
  private request = "";
  private hush: Hush | null = null;
  /** What sent something at once when it was used, and what the page asked when it was pressed. */
  private readonly sendsAtOnce = new Set<string>();
  private readonly asks = new Map<string, string>();
  private pressed = "";
  /** What was pressed last outside a dialog or a menu: it may have brought one up. */
  private opener: { document: string; said: string; words: string } | null = null;
  /** A new tab is on its way, or being taken over. */
  private moving: Promise<unknown> = Promise.resolve();
  private unwatch: ReturnType<typeof setTimeout> | undefined;
  private readonly off: (() => void)[];

  private constructor(
    private readonly chrome: Chrome,
    private readonly options: TabOptions,
  ) {
    this.off = [chrome.on((event) => this.heard(event)), chrome.onNewTab((tab) => this.takes(tab))];
  }

  static async open(chrome: Chrome, options: TabOptions): Promise<Tab> {
    const tab = new Tab(chrome, options);
    const { targetId } = await chrome.send("Target.createTarget", { url: "about:blank", background: true });
    const { sessionId } = await chrome.send("Target.attachToTarget", { targetId, flatten: true });
    await tab.enter(tab.add(String(targetId), String(sessionId)));
    return tab;
  }

  get closed(): boolean {
    return this.chrome.closed || this.sheets.length === 0;
  }

  async close(): Promise<void> {
    for (const off of this.off) off();
    clearTimeout(this.unwatch);
    await Promise.all(this.sheets.splice(0).map((sheet) => this.shut(sheet)));
  }

  place(): Place | null {
    const sheet = this.current();
    return !this.chrome.closed && sheet && isWebAddress(sheet.url) ? { document: sheet.document, address: sheet.url } : null;
  }

  keepTo(reach: Reach): void {
    this.reach = reach;
    this.yes = "";
    this.persons = false;
    this.stopped = "";
  }

  async open(url: string): Promise<PageView> {
    const { sheet } = this;
    this.acts("address");
    sheet.loading = true;
    const { errorText, isDownload } = await this.send("Page.navigate", { url }, LOAD_MS).catch((error: Error): Record<string, unknown> => {
      if (this.closed) throw new BrowserProblem(GONE);
      return { errorText: /no answer/.test(error.message) ? "TIMED_OUT" : error.message };
    });
    if (typeof errorText === "string" && errorText) {
      sheet.loading = false;
      this.explainStop();
      // A download isn't a page: the one before is still there.
      if (/ERR_ABORTED/.test(errorText) && (isDownload === true || this.place())) return this.settled();
      throw new BrowserProblem(reasonFor(errorText) ?? `The page couldn't be opened (${errorText.replace(/^net::/, "").slice(0, 80)}).`);
    }
    return this.settled();
  }

  async follow(url: string, from: Place): Promise<PageView> {
    // From the page, as a click would: the site it leads to sees that, and can keep back what's only for its own pages.
    this.acts("address");
    await this.steady(from, async () => void (await this.run(this.sheet, `location.assign(${JSON.stringify(url)})`).catch(() => {
      throw new BrowserProblem(CHANGED);
    })));
    const view = await this.settled();
    this.explainStop();
    return view;
  }

  async view(): Promise<PageView> {
    const view = await this.snapshot();
    const notes = this.notes;
    this.notes = [];
    return notes.length > 0 ? { ...view, notes } : view;
  }

  async list(): Promise<Listed[]> {
    return (await this.snapshot()).elements;
  }

  private async snapshot(): Promise<PageView> {
    const view = (await this.look(SNAPSHOT)) as PageView | null;
    if (!view) throw new BrowserProblem("The page can't be read. Open it again.");
    return view;
  }

  async inspect(ref: number): Promise<Found | null> {
    const place = this.place();
    const found = (await this.look(inspect(ref))) as Inspected | null;
    if (!found || !place || !samePlace(place, this.place())) return null;
    // What was sent from a box that's empty again, like a chat's, is done with.
    const there = ({ document, mark }: Entered) => (document === place.document ? found.there.find((each) => each.mark === mark) : undefined);
    this.entered = this.entered.filter((each) => !(each.isSent && there(each)?.isEmpty));
    const isShown = (one: Entered) => there(one)?.isEmpty === false || found.filled.some(({ label, value }) => label === one.label && value === one.value);
    const earlier = this.entered.filter((each) => isSameSite(each.site, siteOf(place.address)) && !isShown(each));
    const is = understood(found, place);
    const key = keyOf(is);
    return { ...is, sendsAtOnce: is.sendsAtOnce || this.sendsAtOnce.has(key), asks: this.asks.get(key) ?? "", opener: is.popup && this.opener?.document === place.document ? this.opener : null, earlier: earlier.map(({ label, value, isSent }) => ({ label, value: isSent && value.length > 200 ? `${value.slice(0, 200)}…` : value })) };
  }

  async notice(ref: number): Promise<Notice | null> {
    const found = (await this.look(boxes(ref))) as Notice[];
    return found.find(({ words }) => soundsLikeCookies(words)) ?? null;
  }

  async around(ref: number, again = false): Promise<Around | null> {
    const look = async () => (await this.look(surroundings(ref))) as Around | null;
    const first = await look();
    if (again || !first) return first;
    await wait(TICK_MS);
    const then = await look();
    if (then?.words.length !== first.words.length) return then;
    return { ...then, words: then.words.map((words, at) => (words !== first.words[at] && ticking(words) === ticking(first.words[at]) ? ticking(words) : words)) };
  }

  async leadsInside(url: string): Promise<boolean> {
    if (isInside(url)) return true;
    const find = this.options.lookup ?? (async (host: string) => (await lookup(host, { all: true })).map(({ address }) => address));
    const found = await find(new URL(url).hostname).catch(() => []); // a name nobody knows leads nowhere
    return found.some((address) => isInside(`http://${address.includes(":") ? `[${address}]` : address}/`));
  }

  /** What the bot does now is for this request. What was sent for one before has nothing to do with it. */
  begins(request: string): void {
    if (request !== this.request) this.entered = this.entered.filter(({ isSent }) => !isSent);
    this.request = request;
  }

  private enters({ element, place }: Found, mark: number, value: string): void {
    if (!mark || isSearchBox(element)) return;
    this.entered = this.entered.filter((each) => each.document !== place.document || each.mark !== mark);
    if (value) this.entered.push({ site: siteOf(place.address), label: element.name, value, document: place.document, mark, isSent: false });
  }

  /**
   * Before a step: what isn't final sends nothing (`refuses`, `keepsBack`), for a while after it too. Chrome shows what a
   * page sends without going anywhere only when it's asked to.
   */
  private async quiets(what: Found, yes: string, every: boolean, mark = 0, unasked?: Unasked): Promise<void> {
    const before = this.hush && !yes && this.hush.until > Date.now() && this.hush.every;
    this.hush = yes ? null : { until: Date.now() + HUSH_MS, every: every || before === true, isConsent: unasked === "cookies", key: keyOf(what), mark, told: "" };
    if (this.hush?.every) await this.watch(true);
  }

  private async watch(all: boolean): Promise<void> {
    const types = all ? ["Document", "XHR", "Fetch", "Ping"] : ["Document"];
    await this.send("Fetch.enable", { patterns: types.map((resourceType) => ({ urlPattern: "*", resourceType, requestStage: "Request" })) });
    clearTimeout(this.unwatch);
    if (all) this.unwatch = setTimeout(() => void this.watch(false).catch(() => undefined), HUSH_MS + 1_000);
    this.unwatch?.unref?.();
  }

  /** Whether a page sends something nobody agreed to. Then the bot hears of it, and it's put back as it was. */
  private keepsBack(sheet: Sheet, sending: Sending): boolean {
    const { hush } = this;
    if (!hush || Date.now() > hush.until || this.persons || !(hush.every || sending.isPage) || onlyReads(sending) || (hush.isConsent && savesConsent(sending))) return false;
    if (hush.told) return true;
    hush.told = `This sends something to ${siteOf(sending.url)} at once, and nobody agreed to that, so nothing was sent${hush.mark ? " and it's as it was before" : ""}. If it should be sent, do the same again: then a person is asked.`;
    this.sendsAtOnce.add(hush.key);
    this.entered = this.entered.filter(({ mark, document }) => mark !== hush.mark || document !== sheet.document);
    this.tell(hush.told);
    void this.run(sheet, UNDO).catch(() => undefined);
    return true;
  }

  /** A person agreed to something final on this site, and it was done: what was on that card went along. */
  private sends(place: Place): void {
    this.entered = this.entered.map((each) => (isSameSite(each.site, siteOf(place.address)) ? { ...each, isSent: true } : each));
  }

  /** Runs a script on the page, in the scripts' own world. */
  async look(script: string): Promise<unknown> {
    // A page that goes on to another takes the scripts' world with it: made anew, and asked once more.
    for (let attempt = 1; ; attempt++) {
      try {
        return await this.run(this.sheet, script);
      } catch (error) {
        if (this.closed) throw new BrowserProblem(GONE);
        this.sheet.world = 0;
        if (attempt >= 4) throw error;
        await wait(AFTER_ACTION_MS);
      }
    }
  }

  async click(what: Found, yes: string, unasked?: Unasked): Promise<void> {
    const { x, y } = what;
    await this.steady(what.place, async ({ look, send, left, begins }) => {
      await send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y });
      if (await this.isFrame(look, send, x, y)) throw new BrowserProblem("There's another page's window at that spot, so it isn't pressed: nobody could tell what that would do. Ask the person to do it with browser__ask_person.");
      // The mouse alone can change a page, and so can a moment: only what's still the same under it gets the press.
      const { mark } = (await look(arm(what))) as { mark: number | null };
      if (mark === null) throw new BrowserProblem(CHANGED);
      await this.quiets(what, yes, what.ticked !== null || unasked !== undefined, mark, unasked);
      this.yes = yes;
      this.pressed = keyOf(what);
      this.acts("press");
      const at = { x, y, button: "left", clickCount: 1 };
      begins();
      await send("Input.dispatchMouseEvent", { type: "mousePressed", ...at });
      await send("Input.dispatchMouseEvent", { type: "mouseReleased", ...at });
      // No answer: the page went on, so it got the press.
      if ((await Promise.race([this.run(this.sheet, DISARM).catch(() => false), left])) === true) throw new NothingDone(CHANGED);
      if (what.ticked !== null) this.enters(what, mark, what.ticked && what.element.type !== "radio" ? "No" : "Yes");
      if (yes) this.sends(what.place);
      if (!what.popup) this.opener = { document: what.place.document, said: `Clicked “${what.element.name}”${what.row.length > 0 && what.isListed ? `, in: ${what.row.join(", ").slice(0, 200)}` : ""}`, words: `${what.element.name} · ${what.element.words}` };
    });
  }

  async type(what: Found, text: string, enter: boolean, yes: string): Promise<void> {
    await this.steady(what.place, async ({ look, does, send, begins }) => {
      const sets = ["date", "time", "datetime-local", "month", "week"].includes(what.element.type);
      if (sets || !enter) await this.quiets(what, enter ? "" : yes, sets);
      const press = async (key: string, code: number, typed = "") => {
        const event = { key, code: key, windowsVirtualKeyCode: code, nativeVirtualKeyCode: code };
        await send("Input.dispatchKeyEvent", { type: typed ? "keyDown" : "rawKeyDown", ...event, ...(typed ? { text: typed } : {}) });
        await send("Input.dispatchKeyEvent", { type: "keyUp", ...event });
      };
      // A date is set by the script itself, and a page can go on at that.
      const { state, mark } = ((await (sets ? does : look)(focusField(what, text))) ?? { state: "filled", mark: 0 }) as { state: string; mark: number };
      if (!state) throw new NothingDone(CHANGED);
      if (state === "ready") {
        if (text) await send("Input.insertText", { text });
        else await press("Delete", 46);
      }
      this.enters(what, mark, text);
      if (this.hush && mark) this.hush.mark = mark;
      if (!enter) return void (yes && this.sends(what.place));
      if (!(await look(isFocused(what)))) throw new BrowserProblem("The page went on to something else while this was typed, so Enter wasn't pressed. Read it again.");
      await this.quiets(what, yes, false);
      this.yes = yes;
      this.pressed = keyOf(what);
      this.acts("press");
      begins();
      await press("Enter", 13, "\r");
      if (yes) this.sends(what.place);
    });
  }

  async pick(what: Found, option: string, yes: string): Promise<string[] | null> {
    let answer = { picked: false, options: null as string[] | null, mark: 0 };
    await this.steady(what.place, async ({ does }) => {
      await this.quiets(what, yes, true);
      this.yes = yes;
      this.pressed = keyOf(what);
      this.acts("press");
      answer = ((await does(pickOption(what, option))) ?? { picked: true, options: null, mark: 0 }) as typeof answer;
      if (!answer.picked && !answer.options) throw new NothingDone(CHANGED);
      if (answer.picked) this.enters(what, answer.mark, option);
      if (this.hush) this.hush.mark = answer.mark;
      if (answer.picked && yes) this.sends(what.place);
    });
    return answer.picked ? null : answer.options;
  }

  async back(): Promise<void> {
    const { currentIndex, entries } = (await this.send("Page.getNavigationHistory")) as { currentIndex: number; entries: { id: number; url: string }[] };
    const entry = entries[currentIndex - 1];
    if (entry && isWebAddress(entry.url)) {
      if (addressSoundsFinal(entry.url)) throw new BrowserProblem(`The page before this one is an address that does something by being opened, so it wasn't opened again: ${entry.url.slice(0, 2_000)}\nIf it's needed, open that address yourself with browser__open.`);
      this.reach = { sites: [siteOf(entry.url)], elsewhere: false, address: entry.url, isFinal: false }; // it was there before
      await this.send("Page.navigateToHistoryEntry", { entryId: entry.id });
      return;
    }
    const at = this.sheets.indexOf(this.sheet);
    const before = this.sheets[at - 1];
    if (!before) throw new BrowserProblem("There's no page before this one.");
    this.reach = { sites: [siteOf(before.url)], elsewhere: false, address: before.url, isFinal: false };
    await Promise.all(this.sheets.splice(at).map((sheet) => this.shut(sheet)));
  }

  async settled(): Promise<PageView> {
    await this.rests();
    return this.view();
  }

  /** Once it has loaded and stopped changing, or after a while anyway: some pages never stop. */
  async rests(): Promise<void> {
    await wait(AFTER_ACTION_MS);
    for (let moving: unknown; moving !== this.moving; ) {
      moving = this.moving;
      await moving;
    }
    const until = Date.now() + LOAD_MS;
    const loading = () => !this.closed && this.sheet.loading && Date.now() < until;
    do {
      while (loading()) await wait(50);
      await this.look(QUIET);
    } while (loading());
    this.yes = "";
    if (this.sheet.unreachable) throw new BrowserProblem(reasonFor(String(await this.look("document.body.innerText"))) ?? "That page couldn't be opened: the website didn't answer.");
    const { told } = this.hush ?? { told: "" };
    if (told && this.notes.includes(told)) {
      this.notes = this.notes.filter((note) => note !== told);
      throw new NothingDone(told);
    }
  }

  async picture(): Promise<string> {
    const shoot = (timeoutMs?: number) => this.send("Page.captureScreenshot", { format: "png" }, timeoutMs);
    // A tab that isn't in front draws nothing by itself: Chrome often leaves the first try waiting for that, never the second.
    const { data } = await shoot(PICTURE_MS).catch(() => shoot());
    const name = `${siteOf(this.sheet.url).replace(/[^\w.-]/g, "_").slice(0, 60)}-${randomBytes(3).toString("hex")}.png`;
    return keepCopy(this.options.folder, FROM_THE_WEB, name, Buffer.from(String(data), "base64"));
  }

  async show(): Promise<void> {
    if (!this.options.hasScreen) throw new BrowserProblem("Nobody can see a window on this computer: it has no screen. Say in your reply what the person should do themself.");
    if (this.closed) throw new BrowserProblem("Open the page first with browser__open, then ask.");
    const targetId = this.sheet.target;
    this.persons = true;
    this.acts("press");
    const { windowId } = await this.chrome.send("Browser.getWindowForTarget", { targetId });
    await this.chrome.send("Browser.setWindowBounds", { windowId, bounds: { windowState: "normal" } });
    await this.chrome.send("Target.activateTarget", { targetId });
    await this.send("Page.bringToFront");
  }

  /** Says something with the next page the agent reads. */
  tell(note: string): void {
    this.notes.push(note);
  }

  isShowing(frame: string): boolean {
    return this.sheetOf(frame) !== undefined;
  }

  /**
   * Whether a file that comes from this frame is what comes of something the bot just did. A click can bring files by
   * any way the page likes; an address that was opened is the file itself, not one that the page there drops.
   */
  takesFile(frame: string): boolean {
    if (this.persons) return ++this.acted.files <= MAX_FILES;
    const { at, document, by } = this.acted;
    if (Date.now() - at > FILE_MS || (by === "address" && (this.sheetOf(frame)?.document !== document || this.acted.files > 0))) return false;
    return ++this.acted.files <= MAX_FILES;
  }

  private sheetOf(frame: string): Sheet | undefined {
    return this.sheets.find((sheet) => sheet.frame === frame || sheet.inside.has(frame));
  }

  private acts(by: "address" | "press"): void {
    this.acted = { at: Date.now(), document: this.sheet.document, by, files: 0 };
  }

  /* ---------- One thing on one page ---------- */

  /** The last tab with something in it: a page can open an empty one, and fill it later or never. */
  private current(): Sheet | undefined {
    return this.sheets.findLast((sheet) => sheet.loading || sheet.unreachable || isWebAddress(sheet.url)) ?? this.sheets[0];
  }

  private get sheet(): Sheet {
    const sheet = this.current();
    if (!sheet || this.chrome.closed) throw new BrowserProblem(GONE);
    return sheet;
  }

  private async send(method: string, params: Record<string, unknown> = {}, timeoutMs?: number): Promise<Record<string, unknown>> {
    return this.chrome.send(method, params, this.sheet.session, timeoutMs);
  }

  /** Runs a script in a page once, in the scripts' own world there. */
  private async run(sheet: Sheet, script: string): Promise<unknown> {
    if (!sheet.world) {
      const { executionContextId } = await this.chrome.send("Page.createIsolatedWorld", { frameId: sheet.frame, worldName: WORLD }, sheet.session);
      sheet.world = Number(executionContextId);
    }
    const { result, exceptionDetails } = (await this.chrome.send("Runtime.evaluate", { expression: script, contextId: sheet.world, returnByValue: true, awaitPromise: true }, sheet.session)) as { result?: { value?: unknown }; exceptionDetails?: { text?: string } };
    if (exceptionDetails) throw new Error(exceptionDetails.text ?? "The script failed.");
    return result?.value ?? null;
  }

  /**
   * Does something on the page that was agreed to, and on no other: until it's done, the page can't go on to another
   * one, because every request for one is held back. When it wanted to go before it was done, or had gone already,
   * nothing more is done.
   */
  private async steady(place: Place, act: (on: Steady) => Promise<void>): Promise<void> {
    const { sheet } = this;
    let leaves = () => {};
    const left = new Promise<undefined>((resolve) => (leaves = () => resolve(undefined)));
    const held: Held = (this.held = { go: [], leaves });
    const isSame = () => held.go.length === 0 && this.current() === sheet && samePlace(place, this.place());
    const look = async (script: string) => {
      const answer = isSame() ? await Promise.race([this.run(sheet, script).catch(() => undefined), left]) : undefined;
      if (answer === undefined || !isSame()) throw new BrowserProblem(CHANGED);
      return answer;
    };
    let isDoing = false;
    const begins = () => {
      if (!isSame()) throw new BrowserProblem(CHANGED);
      isDoing = true;
    };
    const does = async (script: string) => {
      begins();
      return Promise.race([this.run(sheet, script), left]);
    };
    try {
      if (!isSame()) throw new BrowserProblem(CHANGED);
      await act({ look, does, begins, left, send: (method, params) => this.chrome.send(method, params, sheet.session) });
    } catch (error) {
      throw isDoing && !(error instanceof NothingDone) ? mayBeDone(error) : error;
    } finally {
      this.held = null;
      for (const go of held.go) go();
    }
  }

  /** Whether a page of its own is what's at this point: also one hidden where the scripts can't look. */
  private async isFrame(look: (script: string) => Promise<unknown>, send: (method: string, params: Record<string, unknown>) => Promise<unknown>, x: number, y: number): Promise<boolean> {
    const [left, top] = (await look("[scrollX, scrollY]")) as [number, number];
    const { backendNodeId, frameId } = (await send("DOM.getNodeForLocation", { x: Math.round(x + left), y: Math.round(y + top) })) as { backendNodeId: number; frameId: string };
    if (frameId !== this.sheet.frame) return true;
    const { node } = (await send("DOM.describeNode", { backendNodeId })) as { node: { nodeName: string } };
    return ["IFRAME", "FRAME", "FENCEDFRAME", "EMBED", "OBJECT"].includes(node.nodeName);
  }

  /* ---------- Tabs, and where they go ---------- */

  private add(target: string, session: string): Sheet {
    const sheet: Sheet = { target, session, frame: target, inside: new Set(), document: "", url: "about:blank", world: 0, loading: false, began: false, unreachable: false, led: new Map() };
    this.sheets.push(sheet);
    return sheet;
  }

  /** Listens to a tab, and stands between it and the network, before anything in it happens. */
  private async enter(sheet: Sheet): Promise<void> {
    const send = (method: string, params: Record<string, unknown> = {}) => this.chrome.send(method, params, sheet.session);
    // First what's heard, then what's there: a page that goes on in between is heard.
    const [, , { frameTree }] = await Promise.all([
      send("Page.enable"),
      send("Fetch.enable", { patterns: [{ urlPattern: "*", resourceType: "Document", requestStage: "Request" }] }),
      send("Page.getFrameTree") as Promise<{ frameTree: { frame: { id: string; loaderId: string; url: string } } }>,
      // A page that a site's own worker answers for would come without its request being seen. Chrome only heeds this
      // while it tells of the network, and nothing of that is kept.
      send("Network.enable", { maxTotalBufferSize: 0, maxResourceBufferSize: 0 }),
      send("Network.setBypassServiceWorker", { bypass: true }),
      // A page made ready behind this one would come without its request being seen.
      send("Page.setPrerenderingAllowed", { isAllowed: false }).catch(() => undefined),
      // It works like a page someone looks at, though its window is behind others or put away.
      send("Emulation.setFocusEmulationEnabled", { enabled: true }),
    ]);
    if (sheet.document) return; // heard of already
    sheet.frame = frameTree.frame.id;
    sheet.document = frameTree.frame.loaderId;
    sheet.url = frameTree.frame.url;
  }

  private async shut({ target }: Sheet): Promise<void> {
    await this.chrome.send("Target.closeTarget", { targetId: target }).catch(() => undefined);
  }

  /** A page of this tab opened another: that's where the bot goes on. */
  private takes({ target, session, opener }: NewTab): boolean {
    if (!this.sheets.some((sheet) => sheet.target === opener)) return false;
    const sheet = this.add(target, session);
    sheet.loading = true;
    // Let go before the answers are there: a tab that cut its tie has no page to give them until it goes on. Chrome does
    // these in order, so what stands between it and the network does by then.
    const entered = Promise.all([this.enter(sheet), this.chrome.letGo(session)]);
    this.moving = Promise.all([this.moving, entered.then(() => wait(BEGIN_MS), () => undefined)]).then(() => {
      if (!sheet.began) sheet.loading = false;
    });
    return true;
  }

  private heard({ method, params, sessionId }: CdpEvent): void {
    if (method === "Target.targetDestroyed") {
      const at = this.sheets.findIndex((sheet) => sheet.target === params.targetId);
      if (at >= 0) this.sheets.splice(at, 1);
      return;
    }
    const sheet = this.sheets.find((each) => each.session === sessionId);
    if (!sheet) return;
    switch (method) {
      case "Page.frameStartedLoading":
        if (params.frameId !== sheet.frame) break;
        sheet.loading = true;
        sheet.began = true;
        break;
      case "Page.frameStoppedLoading":
        if (params.frameId === sheet.frame) sheet.loading = false;
        break;
      case "Page.frameAttached":
        sheet.inside.add(String(params.frameId));
        break;
      case "Page.frameDetached":
        sheet.inside.delete(String(params.frameId));
        break;
      case "Page.frameNavigated": {
        const { frame } = params as { frame: { id: string; parentId?: string; loaderId: string; url: string; unreachableUrl?: string } };
        if (frame.parentId) break;
        sheet.inside.clear();
        sheet.frame = frame.id;
        sheet.document = frame.loaderId;
        sheet.url = frame.url;
        sheet.unreachable = Boolean(frame.unreachableUrl);
        sheet.world = 0;
        break;
      }
      case "Page.navigatedWithinDocument":
        if (params.frameId === sheet.frame) sheet.url = String(params.url);
        break;
      case "Page.windowOpen":
        this.moving = Promise.all([this.moving, wait(BEGIN_MS)]);
        break;
      case "Page.javascriptDialogOpening":
        this.answer(sheet, String(params.type), String(params.message));
        break;
      case "Fetch.requestPaused": {
        const { requestId, frameId, request, redirectedRequestId, resourceType } = params as { requestId: string; frameId: string; request: { url: string; method: string; postData?: string; headers?: Record<string, string> }; redirectedRequestId?: string; resourceType: string };
        const isPage = resourceType === "Document";
        const isKept = this.keepsBack(sheet, { url: request.url, method: request.method, body: request.postData ?? "", isPage });
        if (isKept || !isPage) {
          void this.chrome.send(isKept ? "Fetch.failRequest" : "Fetch.continueRequest", { requestId, ...(isKept ? { errorReason: "Aborted" } : {}) }, sheet.session).catch(() => undefined);
          break;
        }
        const sender = Object.entries(request.headers ?? {}).find(([name]) => name.toLowerCase() === "referer")?.[1] ?? "";
        const by = redirectedRequestId ? (sheet.led.get(redirectedRequestId) ?? "") : sender;
        sheet.led.set(requestId, request.url);
        if (sheet.led.size > 50) sheet.led.delete(sheet.led.keys().next().value as string);
        const go = () => void this.judge(sheet, { requestId, url: request.url, by, isRedirect: Boolean(redirectedRequestId) }, frameId === sheet.frame);
        if (this.held && frameId === sheet.frame) {
          this.held.go.push(go);
          this.held.leaves();
        } else go();
        break;
      }
    }
  }

  /** A request for a page: it goes out, or it doesn't, and the bot hears where that would have led. */
  private async judge(sheet: Sheet, asked: Asked, itself: boolean): Promise<void> {
    const { requestId, url } = asked;
    const refused = itself ? await this.refuses(sheet, asked) : siteOf(url) !== siteOf(sheet.url) && isWebAddress(url) && (await this.leadsInside(url));
    const [method, params] = refused ? ["Fetch.failRequest", { requestId, errorReason: itself ? "Aborted" : "BlockedByClient" }] : ["Fetch.continueRequest", { requestId }];
    void this.chrome.send(method as string, params as Record<string, unknown>, sheet.session).catch(() => undefined);
    if (!itself || !refused) return;
    this.stopped = `This leads to ${refused}, and nobody agreed to that, so it wasn't opened: ${url.slice(0, 2_000)}\nIf it's needed, open that address yourself with browser__open.`;
    this.tell(this.stopped);
    // A tab that was only opened for that stays empty.
    if (sheet !== this.sheets[0] && !isWebAddress(sheet.url)) {
      this.sheets.splice(this.sheets.indexOf(sheet), 1);
      void this.shut(sheet);
    }
  }

  private async refuses(sheet: Sheet, asked: Asked): Promise<string | null> {
    const to = siteOf(asked.url);
    const isNamed = this.reach.sites.some((site) => isSameSite(to, site));
    const agreed = this.persons ? isSameSite(to, siteOf(asked.by)) || (await this.isTyped(sheet, asked)) : isNamed;
    if (!agreed && (await this.leadsInside(asked.url))) return `${to}, in the person's own network`;
    if (this.persons) return null;
    if (!isNamed && !this.reach.elsewhere) return `${to}, another site`;
    // A yes for one address isn't one for the next: "Open the news" is no "Confirm the order".
    const isAsked = asked.url.split("#")[0] === this.reach.address.split("#")[0] || (isNamed && this.reach.isFinal);
    return !isAsked && addressSoundsFinal(asked.url) ? `an address on ${to} that does something by being opened` : null;
  }

  /**
   * Whether the person wrote this address in the window themself. Chrome shows an address before its page is there only
   * then: while a page leads somewhere, the address bar keeps the page's own. An empty tab that a page opened has none to keep.
   */
  private async isTyped(sheet: Sheet, { url, isRedirect }: Asked): Promise<boolean> {
    if (isRedirect || (sheet !== this.sheets[0] && !isWebAddress(sheet.url))) return false;
    const { targetInfo } = (await this.chrome.send("Target.getTargetInfo", { targetId: sheet.target }).catch(() => ({ targetInfo: { url: "" } }))) as { targetInfo: { url: string } };
    return targetInfo.url.split("#")[0] === url.split("#")[0];
  }

  /** For a step that was only to get somewhere, and didn't. */
  private explainStop(): void {
    if (!this.stopped) return;
    this.notes = this.notes.filter((note) => note !== this.stopped);
    throw new BrowserProblem(this.stopped);
  }

  /** "Are you sure?" gets a yes only when a person said yes to what brought it up. */
  private answer(sheet: Sheet, type: string, message: string): void {
    const agreed = type === "confirm" && this.yes !== "";
    const accept = type === "alert" || type === "beforeunload" || (agreed && addsNothing(message, this.yes));
    void this.chrome.send("Page.handleJavaScriptDialog", { accept }, sheet.session).catch(() => undefined);
    const said = message.replace(/\s+/g, " ").trim().slice(0, 300);
    if (type === "confirm" && !accept && this.pressed) this.asks.set(this.pressed, said);
    if (type === "alert") this.tell(`The page said: "${said}"`);
    else if (type !== "beforeunload") this.tell(`The page asked: "${said}" It got ${accept ? "a yes" : "a no, so nothing was done: nobody agreed to that. If it should be a yes, do the same again: then a person is asked with those words"}.`);
  }
}

/** What a control is known by when it's used again, also on the page as it's loaded anew. */
const keyOf = ({ place, element, row, isListed }: Found): string => {
  const { host, pathname } = new URL(place.address);
  return JSON.stringify([host, pathname, element.tag, element.type, element.name, isListed ? row : []]);
};
const reasonFor = (error: string): string | undefined => REASONS.find(([pattern]) => pattern.test(error))?.[1];
const wait = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));
