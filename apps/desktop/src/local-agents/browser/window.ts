/*
 * One tab of the bots' browser (ADR 0058, 0064): a BrowserDriver over Chrome's own protocol. The scripts that read a page
 * run in a world of their own there, so the page can't change what they do; it can change what's on it, which is why
 * everything is looked at again right before it's done.
 *
 * What a page can't get around, because it happens outside it: while the bot has the window, nothing that can change
 * something leaves the browser before a person has seen it (`fateOf`). What a press brings about waits, and a yes lets
 * go exactly that. And every request for a page is held against what the step may lead to (`Reach`).
 */
import { randomBytes } from "node:crypto";
import { lookup } from "node:dns/promises";
import { keepCopy } from "../file-tools";
import type { CdpEvent, Chrome, NewTab, Paused, Taker } from "./chrome";
import { BrowserProblem, CHANGED, mayBeDone, NothingDone, type BrowserDriver, type GivenFile, type Reach, type Step, type Waiting } from "./driver";
import { isInside, isSameSite, isWebAddress, samePlace, siteOf, understood, type Found, type Inspected, type Listed, type Notice, type PageView, type Place } from "./page";
import { drawn, type Box } from "./picture";
import { goesOnWith } from "./habits";
import { BOTS_MS, Holds, PRESS_MS } from "./holds";
import { seesAll, Typed, watches, WORLD } from "./person";
import { areas, arm, boxes, DISARM, focusField, inspect, pickOption, QUIET, SNAPSHOT, TELL, typedInto, type Told } from "./scripts";
import { CARD_BYTES, isReading, isSameRequest, lookOf, saidFrom, saysIn, sendingOf, throughOf, timelessOf, withoutTyped, type Look, type PageRequest } from "./sending";
import { fateOf, type Moment } from "./steps";
import { addressSoundsFinal, soundsLikeCookies } from "./words";

/** Where pictures and downloads go, inside the bot's working folder. */
export const FROM_THE_WEB = "from-the-web";

const LOAD_MS = 20_000;
const AFTER_ACTION_MS = 200;
/** How long a new tab may take to begin loading something. */
const BEGIN_MS = 300;
const PICTURE_MS = 5_000;
/** How wide a picture is at most: enough to read, and small enough to send. */
const PICTURE_WIDTH = 1_280;
/** How many cards one press brings at most. A page that goes on sending after that does it by itself. */
const MAX_CARDS = 5;
/** How long a page gets to send something for a press that says it will. */
const FINAL_MS = 1_200;
/** What comes within this of another belongs with it. */
const TOGETHER_MS = 400;
/** A page that sends on and on is asked about all the same, with what there is by then. */
const GATHER_MS = 2_000;
/** How long a yes counts for the very same request, when the page didn't wait for it. */
const AGREED_MS = 120_000;
/** How long the person has to be quiet before the bot goes on. */
const QUIET_MS = 15_000;
/** How many things the person was refused before may wait for the bot's next step, where there's no window to ask in. */
const MAX_AGAIN = 5;
/** By how much a page's clock can differ from the app's. And a move reaches the page when it draws the next time, after Chrome has answered. */
const CLOCKS_MS = 250;
const MOVES_MS = 2_000;
/** The bot's own mouse and keys are watched until the page has had them, however long it stands still. */
const INPUT_MS = 60 * 60_000;
/** How long after something was done a file can still come of it, and how many. */
const FILE_MS = 60_000;
const MAX_FILES = 20;
/** How many tabs a bot has open at once. */
const MAX_TABS = 8;
const GONE = "The browser was closed. Open the page again with browser__open.";
const BY_ITSELF = "The page tried to save or send something by itself; nothing was sent. If it stays empty without that, open its address once more: browser__open with ask_to_load. Then a person sees what it wants to send, and decides.";
const REFUSED_BEFORE = "The page tried again to send what nobody had agreed to before, so it wasn't sent.";

/** The person did something in the window while the bot's step waited for a yes. */
export const MEANWHILE = "The person did something in the browser window meanwhile, so what the page wanted to send for you was dropped: you sent nothing. They may have done it themself. Look at the page before you do anything about it again.";
const AT_ONCE = "Something on this page sends as soon as it's filled in; nobody had agreed to that, so it wasn't sent. If it should be, use browser__choose or browser__click for that field by itself: then a person is asked.";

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
  /** What every tab of this browser shares; one of its own when there's none. */
  holds?: Holds;
}

/** One tab of the browser as it is now: the bot's own, or one a page of it opened. */
interface Sheet {
  readonly target: string;
  readonly session: string;
  frame: string;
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
  /** The bot pressed or typed something in it, or a page opened it: from then on it sends nothing by itself, wherever it goes. */
  used: boolean;
  /** The person has it, since they pressed or typed something in it: they go and send what they like, until the bot goes on. */
  persons: boolean;
  /** When they last pressed something in it, and whether that was what the bot had pressed. */
  pressed: number;
  isBots: boolean;
  /** When the bot's own mouse and keys were at work in it. */
  readonly inputs: { from: number; to: number }[];
  /** The document of which the bot heard that it wanted to, and how. */
  told: string;
  /** The document in it that the bot pressed or typed something on last. */
  touched: string;
  /** The addresses asked for lately, by request: which one led to the next. */
  readonly led: Map<string, string>;
}

/** What's done on one page, while it can't go on to another. */
interface Steady {
  /** Runs a script that only looks. */
  look(script: string): Promise<unknown>;
  /** From here on, what goes wrong went wrong while it was done. */
  begins(press: Step | null): void;
  /** Does something. No answer: the page wants to send something or to leave for it, and stands still until then. */
  does(act: Promise<unknown>): Promise<unknown>;
}

/** The page as it was right before a press. */
interface Shot {
  png: Buffer;
  width: number;
  outline: Box | null;
  covers: Box[];
}

export class Tab implements BrowserDriver, Taker {
  /** The last one is where the bot is; the ones before it opened the next. */
  private readonly sheets: Sheet[] = [];
  private notes: string[] = [];
  private reach: Reach = { sites: [], elsewhere: false, address: "", isFinal: false };
  /** When the person last did something in the window, and whether they were asked to. */
  private here = 0;
  private handed = false;
  /** What they typed. It stays in this app. */
  private readonly typed = new Typed();
  /** What the bot typed. */
  private readonly wrote: string[] = [];
  /** Where the last step would have led, and why it didn't. */
  private stopped = "";
  /** What was done last that a file can come of. */
  private acted = { at: 0, document: "", by: "press" as "address" | "press", files: 0 };
  /** What the bot pressed last; null once the page may send nothing for it any more. */
  private press: (Step & { at: number; cards: number }) | null = null;
  /** When that was, or typing. */
  private pressed = 0;
  /** Until something is sent for a press that says it does something: what the page wrote down for later, and all that was in what it wanted to send. */
  private owed: { frame: string; written: string[][]; sends: Set<string>; hasMore: boolean } | null = null;
  /** What a person was asked about for it: once more is the page's own idea. */
  private asked: Look[] = [];
  /** It fills in a field, and nothing more. */
  private fills = false;
  /** What the page asked about it. */
  private asks = "";
  private shot: Shot | null = null;
  /** What waits for a person: what they were shown, and what isn't shown yet. */
  private shown: { waiting: Waiting; paused: Paused[]; page: string; dropped: AbortController } | null = null;
  private held: Paused[] = [];
  /** What the person pressed for and someone had said no to: asked about with the bot's next step. */
  private again: Paused[] = [];
  private readonly whenHeld = new Set<() => void>();
  /** What a person agreed to and the page didn't wait for: once more, it goes. */
  private agreed: { requests: PageRequest[]; until: number } | null = null;
  givenUp = 0;
  /** What was let go: where it's sent on to on the same site goes too. */
  private readonly went = new Map<string, string>();
  /** The same, by what Chrome calls it when it tells that it didn't get through. */
  private readonly sent = new Map<string, string>();
  /** Requests for another page, held back while something is pressed or typed. */
  private going: (() => void)[] | null = null;
  /** The sites its pages are from, for the workers they leave behind. */
  private readonly origins = new Set<string>();
  /** Where the bot has been. */
  private readonly known = new Set<string>();
  private readonly inwards = new Map<string, Promise<boolean>>();
  readonly files: GivenFile[] = [];
  private request = "";
  /** A new tab is on its way, or being taken over. */
  private moving: Promise<unknown> = Promise.resolve();
  private readonly off: (() => void)[];
  private readonly holds: Holds;

  private constructor(
    private readonly chrome: Chrome,
    private readonly options: TabOptions,
  ) {
    this.holds = options.holds ?? new Holds(chrome);
    this.off = [chrome.on((event) => this.heard(event)), chrome.onNew(this)];
  }

  static async open(chrome: Chrome, options: TabOptions): Promise<Tab> {
    const tab = new Tab(chrome, options);
    await tab.fresh();
    return tab;
  }

  private async fresh(): Promise<void> {
    const { target, session } = await this.chrome.opens();
    await this.enter(this.add(target, session));
  }

  get closed(): boolean {
    return this.chrome.closed || this.sheets.length === 0;
  }

  async close(): Promise<void> {
    this.drops();
    for (const paused of this.again.splice(0)) this.chrome.fails(paused);
    for (const off of this.off) off();
    await Promise.all(this.sheets.splice(0).map((sheet) => this.shut(sheet)));
  }

  place(): Place | null {
    const sheet = this.current();
    return !this.chrome.closed && sheet && isWebAddress(sheet.url) ? { document: sheet.document, address: sheet.url } : null;
  }

  keepTo(reach: Reach): void {
    this.reach = reach;
    this.holds.goesOn();
    for (const sheet of this.sheets) sheet.persons = false;
    this.stopped = "";
  }

  /** What the bot does now is for this request. What nobody was asked about in the one before has nothing to do with it. */
  begins(request: string): void {
    if (request === this.request) return;
    this.request = request;
    this.handed = false;
    this.here = 0;
    if (!this.shown?.waiting.asked) this.drops();
  }

  taken(): string {
    if (this.handed) return "The person has the browser window now. Finish your reply with what they should do there, and that you go on when they write back.";
    return Date.now() - this.here < QUIET_MS ? "The person is using this browser window right now, so nothing was done in it. Don't work against them: finish your reply, or go on with something else first." : "";
  }

  async open(url: string, isNew: boolean, asks = false): Promise<void> {
    if (isNew && this.place()) {
      while (this.sheets.length >= MAX_TABS) await this.shut(this.sheets.shift()!);
      await this.fresh();
      this.sheets.at(-1)!.loading = true; // from here on it's where the bot is
    }
    const { sheet } = this;
    this.acts("address");
    if (asks) this.press = { title: `Open ${siteOf(url)}`, words: "", where: "", isFinal: false, isConsent: false, at: Date.now(), cards: 0 };
    sheet.loading = true;
    const { errorText, isDownload } = await this.send("Page.navigate", { url }, LOAD_MS).catch((error: Error): Record<string, unknown> => {
      if (this.closed) throw new BrowserProblem(GONE);
      return { errorText: /no answer/.test(error.message) ? "TIMED_OUT" : error.message };
    });
    if (typeof errorText !== "string" || !errorText) return;
    sheet.loading = false;
    this.explainStop();
    // A download isn't a page: the one before is still there.
    if (/ERR_ABORTED/.test(errorText) && (isDownload === true || this.place())) return;
    throw new BrowserProblem(reasonFor(errorText) ?? `The page couldn't be opened (${errorText.replace(/^net::/, "").slice(0, 80)}).`);
  }

  async follow(url: string, from: Place): Promise<void> {
    // From the page, as a click would: the site it leads to sees that, and can keep back what's only for its own pages.
    this.acts("address");
    const goes = async () => void (await this.run(this.sheet, `location.assign(${JSON.stringify(url)})`).catch(() => {
      throw new BrowserProblem(CHANGED);
    }));
    await this.steady(from, goes, false);
    await this.rests();
    this.explainStop();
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
    return found && place && samePlace(place, this.place()) ? understood(found, place) : null;
  }

  async notice(ref: number): Promise<Notice | null> {
    const found = (await this.look(boxes(ref))) as Notice[];
    return found.find(({ words }) => soundsLikeCookies(words)) ?? null;
  }

  async leadsInside(url: string): Promise<boolean> {
    if (isInside(url)) return true;
    const find = this.options.lookup ?? (async (host: string) => (await lookup(host, { all: true })).map(({ address }) => address));
    const found = await find(new URL(url).hostname).catch(() => []); // a name nobody knows leads nowhere
    return found.some((address) => isInside(`http://${address.includes(":") ? `[${address}]` : address}/`));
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

  async click(what: Found, press: Step | null): Promise<void> {
    const { x, y } = what;
    await this.steady(what.place, async ({ look, begins, does }) => {
      // The mouse alone can change a page, and so can a moment: only what's still the same under it gets the press.
      await does(this.input("Input.dispatchMouseEvent", { type: "mouseMoved", x, y }));
      if (await this.isFrame(look, x, y)) throw new BrowserProblem("There's another page's window at that spot, so it isn't pressed: nobody could tell what that would do. Ask the person to do it with browser__ask_person.");
      if ((await look(arm(what))) !== true) throw new BrowserProblem(CHANGED);
      if (press) await this.shoots(what);
      begins(press);
      const at = { x, y, button: "left", clickCount: 1 };
      await does(this.input("Input.dispatchMouseEvent", { type: "mousePressed", ...at }));
      await does(this.input("Input.dispatchMouseEvent", { type: "mouseReleased", ...at }));
      // No answer: the page went on, so it got the press.
      if ((await does(this.run(this.sheet, DISARM).catch(() => false))) === true) throw new NothingDone(CHANGED);
    });
  }

  async type(what: Found, text: string, enter: Step | null): Promise<void> {
    await this.steady(what.place, async ({ look, begins, does }) => {
      const press = async (key: string, code: number, typed = "") => {
        const event = { key, code: key, windowsVirtualKeyCode: code, nativeVirtualKeyCode: code };
        await does(this.input("Input.dispatchKeyEvent", { type: typed ? "keyDown" : "rawKeyDown", ...event, ...(typed ? { text: typed } : {}) }));
        await does(this.input("Input.dispatchKeyEvent", { type: "keyUp", ...event }));
      };
      begins(null);
      const state = await does(this.run(this.sheet, focusField(what, text)));
      if (!state) throw new NothingDone(CHANGED);
      if (state === "ready") {
        if (text) await does(this.input("Input.insertText", { text }));
        else await press("Delete", 46);
      }
      this.wrote.push(text);
      const isThere = await look(typedInto(what));
      if (!enter) return;
      if (!isThere) throw new BrowserProblem("The page went on to something else while this was typed, so Enter wasn't pressed. Read it again.");
      await this.shoots(what);
      begins(enter);
      await press("Enter", 13, "\r");
    });
  }

  async pick(what: Found, option: string, press: Step | null): Promise<void> {
    await this.steady(what.place, async ({ begins, does }) => {
      if (press) await this.shoots(what);
      begins(press);
      if ((await does(this.run(this.sheet, pickOption(what, option)))) === false) throw new NothingDone(CHANGED);
    });
  }

  async before(): Promise<{ address: string; isKnown: boolean } | null> {
    const address = (await this.entryBefore())?.url ?? this.sheets[this.sheets.indexOf(this.sheet) - 1]?.url;
    return address ? { address, isKnown: this.known.has(plainly(address)) } : null;
  }

  private async entryBefore(): Promise<{ id: number; url: string } | null> {
    const { currentIndex, entries } = (await this.send("Page.getNavigationHistory")) as { currentIndex: number; entries: { id: number; url: string }[] };
    const entry = entries[currentIndex - 1];
    return entry && isWebAddress(entry.url) ? entry : null;
  }

  async back(): Promise<void> {
    this.press = null;
    const entry = await this.entryBefore();
    if (entry) return void (await this.send("Page.navigateToHistoryEntry", { entryId: entry.id }));
    const at = this.sheets.indexOf(this.sheet);
    if (at < 1) throw new BrowserProblem("There's no page before this one.");
    await Promise.all(this.sheets.splice(at).map((sheet) => this.shut(sheet)));
  }

  /** Once it has loaded and stopped changing, or after a while anyway: some pages never stop. Sooner when something waits for a person. */
  async rests(): Promise<void> {
    await this.untilHeld(wait(AFTER_ACTION_MS));
    for (let moving: unknown; moving !== this.moving; ) {
      moving = this.moving;
      await moving;
    }
    const until = Date.now() + LOAD_MS;
    const loading = () => !this.closed && this.sheet.loading && Date.now() < until && this.held.length === 0;
    do {
      while (loading()) await wait(50);
      await this.untilHeld(this.look(QUIET));
    } while (loading());
    // A press that says it does something gets a moment to.
    while (this.press?.isFinal && this.held.length === 0 && Date.now() - this.press.at < FINAL_MS) await wait(50);
    if (this.sheet.unreachable) throw new BrowserProblem(reasonFor(String(await this.look("document.body.innerText"))) ?? "That page couldn't be opened: the website didn't answer.");
  }

  private stops(): void {
    for (const tell of [...this.whenHeld]) tell();
  }

  /** What `act` answers; nothing when the page wants to send something meanwhile, or to leave: it may stand still for that. */
  private async untilHeld<Answer>(act: Promise<Answer>): Promise<Answer | undefined> {
    act.catch(() => undefined);
    let stop = () => {};
    const held = new Promise<undefined>((resolve) => this.whenHeld.add((stop = () => resolve(undefined))));
    try {
      return this.held.length > 0 || this.going?.length ? undefined : await Promise.race([act, held]);
    } finally {
      this.whenHeld.delete(stop);
    }
  }

  /* ---------- What waits for a person ---------- */

  get left(): Waiting | null {
    return this.shown?.waiting ?? null;
  }

  get isLate(): boolean {
    return this.held.length > 0 || this.again.length > 0 || this.files.length > 0;
  }

  async waits(): Promise<Waiting | null> {
    if (this.shown) return this.shown.waiting;
    for (;;) {
      this.held.push(...this.again.splice(0));
      await this.rests();
      const until = Date.now() + GATHER_MS;
      for (let count = 0; count !== this.held.length && Date.now() < until; ) {
        count = this.held.length;
        await wait(TOGETHER_MS);
      }
      const paused: Paused[] = [];
      for (const each of this.held.splice(0)) if (!(await this.isKept(each))) paused.push(each);
      if (paused.length === 0) {
        this.settles();
        return null;
      }
      const isAgreed = this.isAgreed(paused);
      this.agreed = null;
      if (isAgreed) {
        await this.lets(paused);
        continue;
      }
      const looks = paused.map(({ request }) => lookOf(request));
      this.asked.push(...looks);
      for (const value of looks.flatMap(({ values }) => values)) this.owed?.sends.add(value);
      // A rule of the person's ends no no, and a server that's older than this doesn't know: so none can cover it.
      const isNo = paused.some((each) => this.holds.isOpen(each, this.sheet.frame) === "no");
      const sends = paused.map(({ request }) => {
        const sending = sendingOf(request, { typed: this.theirs(false), secrets: this.theirs(true), budget: Math.floor(CARD_BYTES / paused.length) });
        return { ...sending, through: isNo || this.press?.isFinal || this.asks || isReading(request) ? null : throughOf(request, sending, this.wrote) };
      });
      const { shot } = this;
      const { title = "Go on with the page", words = "", where = "" } = this.press ?? {};
      const dropped = new AbortController();
      const before = paused.some(({ request }) => this.holds.before(request)?.why === "no") ? "this" : isNo ? "site" : undefined;
      const waiting: Waiting = { title, words, where, address: this.sheet.url, sends, asks: this.asks, before, dropped: dropped.signal, picture: shot && drawn(shot.png, shot.width, shot) };
      this.shown = { waiting, paused, page: this.sheet.frame, dropped };
      return waiting;
    }
  }

  /** What a press wrote down and didn't want to send may go at the next opening, when nobody is asked: then the site holds from the start. */
  private settles(): void {
    const { owed } = this;
    this.owed = null;
    if (!owed) return;
    const isSent = (all: string[]) => all.some((each) => each.length > 2) && all.every((each) => owed.sends.has(each));
    if (owed.hasMore || owed.sends.size === 0 || !owed.written.every(isSent)) this.holds.owes(owed.frame);
  }

  /** One yes is for one of each: the same thing twice needs two. */
  private isAgreed(paused: Paused[]): boolean {
    if (!this.agreed || Date.now() > this.agreed.until) return false;
    const left = [...this.agreed.requests];
    return paused.every(({ request }) => {
      const at = left.findIndex((each) => isSameRequest(each, request));
      return at >= 0 && left.splice(at, 1).length > 0;
    });
  }

  /** Into the person's own network nothing goes from a page out there, whoever says yes. */
  private async isKept(paused: Paused): Promise<boolean> {
    const { url } = paused.request;
    if (isSameSite(siteOf(url), siteOf(this.sheet.url)) || !(await this.goesInside(url))) return false;
    this.chrome.fails(paused, "BlockedByClient");
    this.tell(`The page wanted to send something to ${siteOf(url)}, in the person's own network, so it wasn't sent.`);
    return true;
  }

  private goesInside(url: string): Promise<boolean> {
    const { host } = new URL(url);
    if (!this.inwards.has(host)) this.inwards.set(host, this.leadsInside(url));
    return this.inwards.get(host)!;
  }

  async answers(yes: boolean): Promise<boolean> {
    const { shown } = this;
    this.shown = null;
    this.asks = "";
    if (!shown) return false;
    this.fills = false;
    const requests = shown.paused.map(({ request }) => request);
    if (!yes) {
      this.press = null;
      this.holds.refuses(requests, shown.page, "no");
      for (const paused of shown.paused) this.chrome.fails(paused);
      return true;
    }
    this.settles();
    this.holds.agrees(requests);
    // What comes next belongs to it still, and is asked about by itself. What's only read by then shows how it went.
    const cards = (this.press?.cards ?? 0) + 1;
    this.press = cards < MAX_CARDS ? { ...shown.waiting, isFinal: false, isConsent: false, at: Date.now(), cards } : null;
    const isSent = await this.lets(shown.paused);
    if (isSent) return true;
    this.givenUp++;
    this.agreed = { requests, until: Date.now() + AGREED_MS };
    return false;
  }

  private async lets(paused: Paused[]): Promise<boolean> {
    for (const { id, request, isPage, network } of paused) {
      this.went.set(id, request.url);
      if (network && !isPage) this.sent.set(network, request.url);
    }
    const sent = await Promise.all(paused.map((each) => this.chrome.goes(each)));
    return sent.some(Boolean);
  }

  /** What nobody agreed to isn't sent, whatever becomes of the page. */
  drops(): void {
    const dropped = [...(this.shown?.paused ?? []), ...this.held.splice(0)];
    this.holds.refuses(dropped.map(({ request }) => request), this.shown?.page ?? this.current()?.frame ?? "", "unanswered");
    for (const paused of dropped) this.chrome.fails(paused);
    this.shown = null;
  }

  claims(paused: Paused): number {
    const { tab, request } = paused;
    if (tab && this.isShowing(tab)) return Number.MAX_SAFE_INTEGER;
    if (tab) return this.isPassedOn(paused) ? this.acted.at + 1 : 0;
    if (isReading(request)) return 0;
    // A worker's, that goes on when its page is gone: it says from which site it is, or it's taken for the bot's.
    const said = saidFrom(request);
    return !said || this.origins.has(new URL(said).origin) ? this.acted.at + 1 : 0;
  }

  /** Whether it's the bot's press that a tab of the person's on the same site sends for: pages can tell each other what to do. */
  private isPassedOn({ tab, request }: Paused): boolean {
    const [sheet, { own }] = [this.current(), this.holds];
    if (!sheet || !this.press || Date.now() - this.press.at > PRESS_MS || !own.has(tab) || this.holds.siteOf(tab) !== this.holds.siteOf(sheet.frame)) return false;
    const isTheirs = own.last(tab).at > this.press.at && Date.now() - this.press.at > BOTS_MS;
    return !isTheirs && (!isReading(request) || addressSoundsFinal(request.url));
  }

  /** The tab it's from. A worker's is for every page of its site: for the person's, when they have one of them. */
  private sheetOf({ tab, request }: Paused): Sheet | undefined {
    if (tab) return this.sheets.find(({ target }) => target === tab) ?? this.current();
    const said = saidFrom(request);
    return this.sheets.find(({ persons, url }) => persons && said && URL.canParse(url) && new URL(url).origin === new URL(said).origin) ?? this.current();
  }

  takesRequest(paused: Paused): void {
    const sheet = this.sheetOf(paused);
    if (!sheet) return this.chrome.fails(paused);
    const { request, isPage, type } = paused;
    const from = this.went.get(paused.before);
    if (from && isSameSite(siteOf(from), siteOf(request.url))) {
      this.went.set(paused.id, request.url);
      return isPage ? this.leaves(sheet, paused) : void this.chrome.goes(paused);
    }
    const press = this.press && Date.now() - this.press.at < PRESS_MS ? this.press : null;
    const isPassedOn = paused.tab !== "" && !this.isShowing(paused.tab);
    // What comes right after the bot's press is the bot's, though the person did something just then.
    const isPersons = sheet.persons && !isPassedOn && Date.now() - this.pressed > BOTS_MS;
    const before = isPage && this.isOpened(request) ? null : this.holds.before(request);
    const look = isReading(request) ? null : lookOf(request);
    // Before the bot does anything on it, it's the page that sends, unless the person just pressed something.
    if (look && sheet.touched !== sheet.document && Date.now() - sheet.pressed > PRESS_MS) this.holds.habits.saw(look, sheet.document);
    // What it says all the time, or goes on with after someone was asked, is no press's.
    const isItsOwn = look !== null && ((this.acted.by === "press" && this.holds.habits.has(look)) || this.asked.some((each) => goesOnWith(each, look)));
    if (isPersons && (before || !(isPage && isReading(request)))) {
      const becomes = this.holds.theirs(paused, { at: sheet.pressed, isBots: sheet.isBots }, { typed: this.theirs(false), secrets: this.theirs(true) }, this.wrote);
      if (becomes === "asked") return;
      if (becomes === "waits") return this.waitsAgain(paused);
      if (becomes === "refused") {
        this.chrome.fails(paused);
        return this.tellOnce(sheet, REFUSED_BEFORE);
      }
    }
    const isFree = !sheet.used && !this.holds.isHeld(paused, sheet.frame);
    const isRegular = !isPersons && !isFree && !before && !isPage && !isReading(request) && this.holds.isRegular(paused, this.wrote);
    const moment: Moment = { isPersons, isFree, press: isItsOwn ? null : press };
    const fate = isRegular ? "goes" : fateOf({ request, isPage, type, page: sheet.url }, moment);
    // What was refused doesn't go by itself, also when it's only read or counts something. A page that leads there is
    // stopped on its way (`refuses`).
    const isAgain = before !== null && !isPersons && fate === "goes" && (press !== null || !isPage || !isReading(request));
    switch (isAgain ? (press ? "waits" : "refused") : fate) {
      case "waits":
        this.held.push(paused);
        return this.stops();
      case "goes":
        if (isFree && !isPersons && !isReading(request) && Date.now() - sheet.pressed > PRESS_MS) this.holds.learns(paused);
        if (isPassedOn) return void this.chrome.goes(paused);
        if (isPage) return this.leaves(sheet, paused);
        if (isReading(request) || isSameSite(siteOf(request.url), siteOf(sheet.url))) return void this.chrome.goes(paused);
        return void this.isKept(paused).then((isKept) => !isKept && this.chrome.goes(paused));
      case "refused":
        this.holds.refuses([request], sheet.frame, "itself");
        this.chrome.fails(paused);
        if (before) return this.tellOnce(sheet, REFUSED_BEFORE);
        return this.tellOnce(sheet, this.fills ? AT_ONCE : BY_ITSELF);
      case "quietly":
        return this.chrome.fails(paused);
    }
  }

  /** Of a page that keeps trying the bot hears once. */
  private tellOnce(sheet: Sheet, note: string): void {
    if (sheet.told === `${sheet.document} ${note}`) return;
    sheet.told = `${sheet.document} ${note}`;
    this.tell(note);
  }

  /** There's no window to ask the person in: with the bot's next step there's a card. A page that keeps trying has one of each there. */
  private waitsAgain(paused: Paused): void {
    const at = this.again.findIndex(({ request }) => timelessOf(request) === timelessOf(paused.request));
    if (at >= 0) this.chrome.fails(this.again.splice(at, 1)[0]);
    if (this.again.length >= MAX_AGAIN) this.chrome.fails(this.again.shift()!);
    this.again.push(paused);
  }

  /** Whether the bot is opening this very address: it was asked about by itself. */
  private isOpened = (request: PageRequest): boolean => isReading(request) && this.acted.by === "address" && plainly(request.url) === plainly(this.reach.address);

  /* ---------- Pictures, and the person ---------- */

  /** A picture isn't worth a step: without one, the card says so. */
  private async shoots(what: Found): Promise<void> {
    this.shot = await this.shoot(what.element.ref).catch(() => null);
  }

  private async shoot(ref: number): Promise<Shot> {
    const { width, height, left, top, dense, outline, covers } = (await this.run(this.sheet, areas(ref, this.theirs().map((each) => each.trim()).filter((each) => each.length > 2), this.typed.fields))) as { width: number; height: number; left: number; top: number; dense: number; outline: Box | null; covers: Box[] };
    const clip = { x: left, y: top, width, height, scale: Math.min(1, PICTURE_WIDTH / width) / dense };
    const take = () => this.send("Page.captureScreenshot", { format: "png", clip }, PICTURE_MS);
    // A tab that isn't in front draws nothing by itself, and Chrome waits for that: a second try makes it draw. The first
    // one's picture is taken then: the second's can be half done.
    const second = wait(AFTER_ACTION_MS).then(take);
    second.catch(() => undefined);
    const { data } = await take().catch(() => second);
    return { png: Buffer.from(String(data), "base64"), width, outline, covers };
  }

  async picture(): Promise<string> {
    const shot = await this.shoot(0);
    const picture = drawn(shot.png, shot.width, shot);
    if (!picture) throw new BrowserProblem("The picture couldn't be made. Read the page instead.");
    const name = `${siteOf(this.sheet.url).replace(/[^\w.-]/g, "_").slice(0, 60)}-${randomBytes(3).toString("hex")}.png`;
    return keepCopy(this.options.folder, FROM_THE_WEB, name, picture);
  }

  async show(): Promise<void> {
    if (!this.options.hasScreen) throw new BrowserProblem("Nobody can see a window on this computer: it has no screen. Say in your reply what the person should do themself.");
    if (this.closed) throw new BrowserProblem("Open the page first with browser__open, then ask.");
    const targetId = this.sheet.target;
    this.handed = true;
    this.press = null;
    this.acts("press");
    const { windowId } = await this.chrome.send("Browser.getWindowForTarget", { targetId });
    await this.chrome.send("Browser.setWindowBounds", { windowId, bounds: { windowState: "normal" } });
    await this.chrome.send("Target.activateTarget", { targetId });
    await this.send("Page.bringToFront");
  }

  hides(text: string): string {
    const cover = "[typed by the person]";
    return withoutTyped(withoutTyped(text, this.theirs(true), cover, 3), this.theirs(false), cover);
  }

  /** What they typed. `isSecret`: only their passwords, cards and codes, or only the rest. */
  private theirs(isSecret?: boolean): string[] {
    return [...this.typed.said(isSecret), ...this.holds.own.typed.said(isSecret)];
  }

  /**
   * What the scripts in a page tell of its mouse and keys. The bot's own look the same there, but for the time: whatever
   * comes while Chrome is busy with one of them is it. And only a real press or key makes a tab the person's. What just comes into a field may be the page's doing.
   */
  private sees(sheet: Sheet, payload: string): void {
    const told = JSON.parse(payload) as Told;
    const { at, here, presses, isBots, field } = told;
    const late = here === "pointermove" ? MOVES_MS : CLOCKS_MS;
    if (sheet.inputs.some(({ from, to }) => at >= from - CLOCKS_MS && at <= to + late)) return;
    if (field) return sheet.persons ? this.typed.into(told) : undefined;
    this.here = Date.now();
    if (here !== "pointerdown" && here !== "keydown") return;
    sheet.persons = true;
    if (presses) [sheet.pressed, sheet.isBots] = [Date.now(), isBots];
    this.press = null;
    this.agreed = null;
    const { shown } = this;
    if (!shown && this.held.length === 0) return;
    this.drops();
    shown?.dropped.abort();
    if (!shown || shown.waiting.asked) this.tell(MEANWHILE);
  }

  tell(note: string): void {
    this.notes.push(note);
  }

  /** `tab`: what Chrome calls it. */
  isShowing(tab: string): boolean {
    return this.sheets.some(({ target }) => target === tab);
  }

  /**
   * Whether a file that comes from this tab is what comes of something the bot just did. A click can bring files by
   * any way the page likes; an address that was opened is the file itself, not one that the page there drops.
   */
  takesFile(tab: string): boolean {
    if (this.sheets.some(({ target, persons }) => persons && target === tab)) return ++this.acted.files <= MAX_FILES;
    const { at, document, by } = this.acted;
    if (Date.now() - at > FILE_MS || (by === "address" && (this.sheets.find(({ target }) => target === tab)?.document !== document || this.acted.files > 0))) return false;
    return ++this.acted.files <= MAX_FILES;
  }

  private acts(by: "address" | "press"): void {
    this.fills = false;
    if (by === "address") this.press = null;
    this.asked = [];
    this.acted = { at: Date.now(), document: this.sheet.document, by, files: 0 };
  }

  /* ---------- One thing on one page ---------- */

  /** The last tab with something in it: a page can open an empty one, and fill it later or never. */
  private current(): Sheet | undefined {
    return this.sheets.findLast((sheet) => sheet.loading || sheet.unreachable || isWebAddress(sheet.url)) ?? this.sheets.at(-1);
  }

  private get sheet(): Sheet {
    const sheet = this.current();
    if (!sheet || this.chrome.closed) throw new BrowserProblem(GONE);
    return sheet;
  }

  private async send(method: string, params: Record<string, unknown> = {}, timeoutMs?: number): Promise<Record<string, unknown>> {
    return this.chrome.send(method, params, this.sheet.session, timeoutMs);
  }

  /** The bot's own mouse and keys. Chrome answers once the page has had them, so until then it's them a page tells of. */
  private async input(method: string, params: Record<string, unknown>): Promise<unknown> {
    const { inputs, session } = this.sheet;
    const mine = { from: Date.now(), to: Infinity };
    inputs.push(mine);
    const had = this.chrome.send(method, params, session, INPUT_MS).finally(() => {
      mine.to = Date.now();
      while (inputs.length > 100 && inputs[0].to < Date.now() - 60_000) inputs.shift();
    });
    had.catch(() => undefined);
    return Promise.race([had, wait(LOAD_MS).then(() => Promise.reject(new Error(`${method} got no answer.`)))]);
  }

  /** Runs a script in a page once, in the scripts' own world there. */
  private async run(sheet: Sheet, script: string): Promise<unknown> {
    if (!sheet.world) {
      const { executionContextId } = await this.chrome.send("Page.createIsolatedWorld", { frameId: sheet.frame, worldName: WORLD }, sheet.session);
      sheet.world = Number(executionContextId);
    }
    const { result, exceptionDetails } = (await this.chrome.send("Runtime.evaluate", { expression: script, contextId: sheet.world, returnByValue: true, awaitPromise: true }, sheet.session)) as { result?: { value?: unknown }; exceptionDetails?: { text?: string; exception?: { description?: string } } };
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text ?? "The script failed.");
    return result?.value ?? null;
  }

  /**
   * Does something on the page that was looked at, and on no other: until it's done, the page can't go on to another one,
   * because every request for one is held back. When it wanted to go before it was done, or had gone already, nothing more
   * is done. `presses`: it's a press or typing, after which the site holds back what it wants to send, in every tab.
   */
  private async steady(place: Place, act: (on: Steady) => Promise<void>, presses = true): Promise<void> {
    const { sheet } = this;
    const going: (() => void)[] = (this.going = []);
    const isSame = () => going.length === 0 && this.held.length === 0 && !sheet.persons && this.current() === sheet && samePlace(place, this.place());
    const look = async (script: string) => {
      const answer = isSame() ? await this.untilHeld(this.run(sheet, script).catch(() => undefined)) : undefined;
      if (answer === undefined || !isSame()) throw new BrowserProblem(CHANGED);
      return answer;
    };
    let isDoing = false;
    const begins = (press: Step | null) => {
      if (!isSame()) throw new BrowserProblem(CHANGED);
      isDoing = true;
      this.asks = "";
      this.acts("press");
      this.press = press && { ...press, at: Date.now(), cards: 0 };
      this.pressed = Date.now();
      this.owed = press?.isFinal ? { frame: sheet.frame, written: [], sends: new Set(), hasMore: false } : null;
      sheet.touched = sheet.document;
      this.fills = !press;
      this.holds.begins(sheet.frame, sheet.url);
    };
    try {
      if (!isSame()) throw new BrowserProblem(CHANGED);
      sheet.used = true;
      if (presses) this.holds.begins(sheet.frame, sheet.url);
      this.press = null;
      await act({ look, begins, does: (doing) => this.untilHeld(doing) });
    } catch (error) {
      throw isDoing && !(error instanceof NothingDone) ? mayBeDone(error) : error;
    } finally {
      this.going = null;
      for (const go of going) go();
    }
  }

  /** Whether a page of its own is what's at this point: also one hidden where the scripts can't look. */
  private async isFrame(look: (script: string) => Promise<unknown>, x: number, y: number): Promise<boolean> {
    const [left, top] = (await look("[scrollX, scrollY]")) as [number, number];
    const { backendNodeId, frameId } = (await this.send("DOM.getNodeForLocation", { x: Math.round(x + left), y: Math.round(y + top) })) as { backendNodeId: number; frameId: string };
    if (frameId !== this.sheet.frame) return true;
    const { node } = (await this.send("DOM.describeNode", { backendNodeId })) as { node: { nodeName: string } };
    return ["IFRAME", "FRAME", "FENCEDFRAME", "EMBED", "OBJECT"].includes(node.nodeName);
  }

  /* ---------- Tabs, and where they go ---------- */

  private add(target: string, session: string, used = false): Sheet {
    const sheet: Sheet = { target, session, frame: target, document: "", url: "about:blank", world: 0, loading: false, began: false, unreachable: false, used, persons: false, pressed: 0, isBots: false, inputs: [], told: "", touched: "", led: new Map() };
    this.sheets.push(sheet);
    return sheet;
  }

  /** Listens to a tab before anything in it happens. */
  private async enter(sheet: Sheet): Promise<void> {
    const send = (method: string, params: Record<string, unknown> = {}) => this.chrome.send(method, params, sheet.session);
    // First what's heard, then what's there: a page that goes on in between is heard.
    const [, , { frameTree }] = await Promise.all([
      send("Page.enable"),
      send("DOMStorage.enable"),
      send("Page.getFrameTree") as Promise<{ frameTree: { frame: { id: string; loaderId: string; url: string } } }>,
      seesAll(this.chrome, sheet.session),
      // A page made ready behind this one would come without its request being seen.
      send("Page.setPrerenderingAllowed", { isAllowed: false }).catch(() => undefined),
      // It works like a page someone looks at, though its window is behind others or put away.
      send("Emulation.setFocusEmulationEnabled", { enabled: true }),
      watches(this.chrome, sheet.session),
    ]);
    if (sheet.document) return; // heard of already
    sheet.frame = frameTree.frame.id;
    sheet.document = frameTree.frame.loaderId;
    sheet.url = frameTree.frame.url;
  }

  meets(tab: string, session: string): void {
    if (this.isShowing(tab)) void watches(this.chrome, session).catch(() => undefined);
  }

  private async shut({ target }: Sheet): Promise<void> {
    this.holds.closes(target);
    await this.chrome.send("Target.closeTarget", { targetId: target }).catch(() => undefined);
  }

  /** A page of this tab opened another: that's where the bot goes on. */
  takesTab({ target, session, opener }: NewTab): boolean {
    if (!this.isShowing(opener)) return false;
    const sheet = this.add(target, session, true);
    sheet.persons = this.sheets.some((each) => each.target === opener && each.persons);
    sheet.loading = true;
    // Let go before the answers are there: a tab that cut its tie has no page to give them until it goes on. Chrome does
    // these in order, so what stands between it and the network does by then.
    const entered = Promise.all([this.enter(sheet), this.chrome.letGo(session)]);
    this.moving = Promise.all([this.moving, entered.then(() => wait(BEGIN_MS), () => undefined)]).then(() => {
      if (!sheet.began) sheet.loading = false;
    });
    return true;
  }

  private heard({ method, params, sessionId = "" }: CdpEvent): void {
    if (method === "Target.targetDestroyed") {
      const at = this.sheets.findIndex((sheet) => sheet.target === params.targetId);
      if (at < 0) return;
      // One that the person used and closed may still save what they did.
      for (const { target, persons } of this.sheets.splice(at, 1)) if (!persons) this.holds.closes(target);
      return;
    }
    const tab = this.chrome.tabOf(sessionId);
    if (method === "Runtime.bindingCalled" && params.name === TELL) {
      const seen = this.sheets.find(({ target, session }) => target === tab || session === sessionId);
      if (seen) this.sees(seen, String(params.payload));
      return;
    }
    if (method === "Page.frameNavigated" && this.isShowing(tab)) {
      const { url } = params.frame as { url: string };
      if (isWebAddress(url)) this.origins.add(new URL(url).origin);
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
      case "Page.frameNavigated": {
        const { frame } = params as { frame: { id: string; parentId?: string; loaderId: string; url: string; unreachableUrl?: string } };
        if (frame.parentId) break;
        sheet.frame = frame.id;
        sheet.document = frame.loaderId;
        sheet.unreachable = Boolean(frame.unreachableUrl);
        sheet.world = 0;
        this.arrives(sheet, frame.url);
        break;
      }
      case "Page.navigatedWithinDocument":
        if (params.frameId === sheet.frame) this.arrives(sheet, String(params.url));
        break;
      case "Network.loadingFailed":
        this.failed(String(params.requestId), String(params.errorText));
        break;
      case "DOMStorage.domStorageItemAdded":
      case "DOMStorage.domStorageItemUpdated":
        this.owed?.written.push(saysIn(String(params.key), String(params.newValue)));
        break;
      case "Storage.indexedDBContentUpdated":
        if (this.owed) this.owed.hasMore = true; // nobody can tell what
        break;
      case "Page.windowOpen":
        this.moving = Promise.all([this.moving, wait(BEGIN_MS)]);
        break;
      case "Page.javascriptDialogOpening":
        this.answer(sheet, String(params.type), String(params.message));
        break;
    }
  }

  /** What a person agreed to left the browser and got no answer. A page may say nothing of that. */
  private failed(network: string, error: string): void {
    const to = this.sent.get(network);
    if (!to || !this.sent.delete(network)) return;
    if (/INTERNET_DISCONNECTED|NAME_NOT_RESOLVED|ADDRESS_UNREACHABLE|CONNECTION_REFUSED|PROXY_CONNECTION_FAILED/.test(error)) this.tell(`What the person agreed to didn't get to ${siteOf(to)}: ${reasonFor(error) ?? "it couldn't be reached."} Nothing was sent. Say so.`);
    else if (/CONNECTION_|EMPTY_RESPONSE|TIMED_OUT|NETWORK_CHANGED|NETWORK_IO_SUSPENDED|SSL_/.test(error)) this.tell(`${siteOf(to)} gave no answer to what the person agreed to, so nobody can say whether it arrived. Look there before you do it again.`);
  }

  private arrives(sheet: Sheet, url: string): void {
    sheet.url = url;
    if (isWebAddress(url)) void this.chrome.send("Storage.trackIndexedDBForOrigin", { origin: new URL(url).origin }, sheet.session).catch(() => undefined);
    if (!sheet.persons && !this.handed) this.known.add(plainly(url));
  }

  /** A request for a page: judged now, or once what's done on this one is done. */
  private leaves(sheet: Sheet, paused: Paused): void {
    sheet.led.set(paused.id, paused.request.url);
    if (sheet.led.size > 50) sheet.led.delete(sheet.led.keys().next().value as string);
    const go = () => void this.judge(sheet, paused);
    if (!this.going || paused.frame !== sheet.frame) return go();
    this.going.push(go);
    this.stops();
  }

  /** It goes out, or it doesn't, and the bot hears where that would have led. */
  private async judge(sheet: Sheet, paused: Paused): Promise<void> {
    const { url } = paused.request;
    const itself = paused.frame === sheet.frame;
    const refused = itself ? await this.refuses(sheet, paused) : siteOf(url) !== siteOf(sheet.url) && (await this.goesInside(url));
    if (!refused) return void this.chrome.goes(paused);
    this.chrome.fails(paused, itself ? "Aborted" : "BlockedByClient");
    if (!itself) return;
    this.stopped = `This leads to ${refused}, and nobody agreed to that, so it wasn't opened: ${url.slice(0, 2_000)}\nIf it's needed, open that address yourself with browser__open.`;
    this.tell(this.stopped);
    // A tab that was only opened for that stays empty.
    if (sheet !== this.sheets[0] && !isWebAddress(sheet.url)) {
      this.sheets.splice(this.sheets.indexOf(sheet), 1);
      void this.shut(sheet);
    }
  }

  private async refuses(sheet: Sheet, paused: Paused): Promise<string | null> {
    const { url, headers } = paused.request;
    const to = siteOf(url);
    const isNamed = this.reach.sites.some((site) => isSameSite(to, site));
    /** The address that led there: the page it was asked from, or the one that sent it on. */
    const by = paused.before ? (sheet.led.get(paused.before) ?? "") : (Object.entries(headers ?? {}).find(([name]) => name.toLowerCase() === "referer")?.[1] ?? "");
    const isTheirs = sheet.persons || this.handed;
    const isTyped = isTheirs && (await this.isTyped(sheet, paused));
    if (isTyped) sheet.persons = true;
    if (!(isTheirs ? isTyped || isSameSite(to, siteOf(by)) : isNamed) && (await this.leadsInside(url))) return `${to}, in the person's own network`;
    if (!sheet.persons && !this.isOpened(paused.request) && this.holds.before(paused.request)) return `an address on ${to} that someone was asked about before`;
    if (isTheirs) return null;
    if (!isNamed && !this.reach.elsewhere) return `${to}, another site`;
    // A yes for one address isn't one for the next: "Open the news" is no "Confirm the order".
    const isAsked = plainly(url) === plainly(this.reach.address) || (isNamed && this.reach.isFinal);
    return !isAsked && addressSoundsFinal(url) ? `an address on ${to} that does something by being opened` : null;
  }

  /**
   * Whether the person wrote this address in the window themself. Chrome shows an address before its page is there only
   * then: while a page leads somewhere, the address bar keeps the page's own. An empty tab that a page opened has none to keep.
   */
  private async isTyped(sheet: Sheet, { request, before }: Paused): Promise<boolean> {
    if (before || (sheet !== this.sheets[0] && !isWebAddress(sheet.url))) return false;
    const { targetInfo } = (await this.chrome.send("Target.getTargetInfo", { targetId: sheet.target }).catch(() => ({ targetInfo: { url: "" } }))) as { targetInfo: { url: string } };
    return plainly(targetInfo.url) === plainly(request.url);
  }

  /** For a step that was only to get somewhere, and didn't. */
  private explainStop(): void {
    if (!this.stopped) return;
    this.notes = this.notes.filter((note) => note !== this.stopped);
    throw new BrowserProblem(this.stopped);
  }

  /** "Are you sure?" gets a yes when the bot's press brought it up: what the page does then waits for a person, with these words. */
  private answer(sheet: Sheet, type: string, message: string): void {
    const accept = type === "alert" || type === "beforeunload" || (type === "confirm" && this.press !== null && !sheet.persons);
    void this.chrome.send("Page.handleJavaScriptDialog", { accept }, sheet.session).catch(() => undefined);
    const said = message.replace(/\s+/g, " ").trim().slice(0, 300);
    if (type === "alert") return this.tell(`The page said: "${said}"`);
    if (type === "beforeunload") return;
    if (accept) {
      this.asks = said;
      this.press!.isFinal = true;
    }
    this.tell(`The page asked: "${said}" It got ${accept ? "a yes" : "no answer"}.`);
  }
}

/** The address without the spot on its page. */
const plainly = (url: string): string => url.split("#")[0];
const reasonFor = (error: string): string | undefined => REASONS.find(([pattern]) => pattern.test(error))?.[1];
const wait = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));
