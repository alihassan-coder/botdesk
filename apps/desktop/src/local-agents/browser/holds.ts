/*
 * Which sites hold back what their pages want to send, in one bot's browser (ADR 0064): from the bot's first press or
 * typing there, in every tab of it, the person's own included. What wasn't agreed to isn't sent later in some other way
 * either, and for as long as something like that is left, its site starts so the next time the browser opens. What a page
 * sent by itself before the bot came is none of the bot's doing, and goes on.
 */
import { createHmac, randomBytes } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import type { Chrome, NewTab, Paused, Taker } from "./chrome";
import { OwnTabs } from "./person";
import { beatOf, CARD_BYTES, gistOf, isReading, saidFrom, sendingOf, thingOf, type PageRequest, type Sending } from "./sending";
import { fateOf, type Fate } from "./steps";
import { addressSoundsFinal } from "./words";

/** How long something that wasn't agreed to is kept, and a site starts so. */
const KEPT_MS = 30 * 24 * 60 * 60_000;
const MAX_KEPT = 1_000;
/** Of one site, how much that nobody was asked about. */
const MAX_BY_ITSELF = 50;
const MAX_THINGS = 20;
const MAX_KNOWN = 5_000;
/** How long after a press what a page sends still comes of it. After that it's the page's own idea. */
export const PRESS_MS = 15_000;
/** How long after the person's own press something that was refused before can come of it. */
const THEIRS_MS = 5_000;
/** How long after the bot's press what its site sends is the bot's, also when the person does something meanwhile. */
export const BOTS_MS = 3_000;

/** Why something wasn't sent: someone said no; a person saw it, or would have, and did something else first; or the page wanted to by itself. The strongest first. */
const WHYS = ["no", "unanswered", "itself"] as const;
export type Why = (typeof WHYS)[number];
const strongest = (whys: readonly Why[]): Why | undefined => WHYS.find((why) => whys.includes(why));

/** What the person is asked when their own press brings up something they said no to. */
export interface Again {
  /** "this": just that, but for a time or a number of its own. "alike": nearly. "open": nobody had answered yet. */
  before: "this" | "alike" | "open";
  /** Where it would go, in short: "DELETE shop.example.com/items/7". */
  what: string;
  sending: Sending;
  /** Where the browser's window is on the screen; null when nobody knows. */
  over: { x: number; y: number; width: number; height: number } | null;
}
/** Asks them outside the page, at once. Only a clear yes is one. `gone`: the page or the browser closed. */
export type AskAgain = (question: Again, gone: AbortSignal) => Promise<boolean>;

/** What was refused, by what it comes to. */
interface Refusal {
  until: number;
  sites: string[];
  /** Why, for each that comes to it. */
  things: Record<string, Why>;
}

interface Within {
  host: string;
  /** The domain someone registered: "example.com" for shop.example.com, as Chrome's own list has it. */
  site: string;
  url: string;
  /** The browser's own mark for the document in it. */
  document: string;
}

/** What a page sent by itself: from which site, and how often from one page at most. */
interface Beat {
  site: string;
  document: string;
  inOne: number;
  most: number;
}

/** The person's last press in a tab, and whether it was on what the bot had pressed there. */
export interface Pressed {
  at: number;
  isBots: boolean;
}

const hostOf = (url: string): string => (URL.canParse(url) ? new URL(url).hostname : "");
const isWithin = (host: string, site: string): boolean => host !== "" && (host === site || host.endsWith(`.${site}`));

export class Holds implements Taker {
  /** The sites that hold, and when the bot last did something there; 0: they did from the start. */
  private readonly sites = new Map<string, number>();
  private readonly refused = new Map<string, Refusal>();
  private readonly beats = new Map<string, Beat>();
  /** The tabs that are closing or closed, and not by the person. */
  private readonly closed = new Set<string>();
  private readonly frames = new Map<string, Within>();
  readonly own: OwnTabs;
  /** The question that's open, and for which press each was answered last. */
  private asking: { tab: string; gone: AbortController } | null = null;
  private readonly answered = new Map<string, number>();
  /** Nothing in the file says what was refused: a short code could be guessed from a bare hash. */
  private salt = randomBytes(16).toString("base64");

  /** `file`: where they're kept, beside the sign-ins; null for as long as the browser is open. `asks`: null where nobody sees a window. */
  constructor(
    private readonly chrome: Chrome,
    private readonly file: string | null = null,
    private readonly asks: AskAgain | null = null,
  ) {
    this.read();
    this.own = new OwnTabs(chrome);
    chrome.onNew(this);
    chrome.on(({ method, params }) => {
      if (method === "closed" || (method === "Target.targetDestroyed" && params.targetId === this.asking?.tab)) return this.asking?.gone.abort();
      if (method !== "Page.frameNavigated") return;
      const { id, url, loaderId, domainAndRegistry } = params.frame as { id: string; url: string; loaderId: string; domainAndRegistry?: string };
      const host = hostOf(url);
      this.frames.set(id, { host, site: domainAndRegistry || host, url, document: loaderId });
      if (this.frames.size > 2_000) this.frames.delete(this.frames.keys().next().value!);
    });
  }

  /** The bot presses or types something on the page in this frame: from now on its site holds. */
  begins(frame: string, address: string): void {
    const site = this.siteOf(frame) || hostOf(address);
    if (site) this.sites.set(site, Date.now());
  }

  siteOf = (frame: string): string => this.frames.get(frame)?.site ?? "";

  /** Whether it has to do with a site that holds: it goes there, or comes from there. `page`: the frame of the page it's in. */
  isHeld = (paused: Pick<Paused, "request" | "frame">, page = ""): boolean => this.heldBy(paused, page).length > 0;

  private heldBy({ request, frame }: Pick<Paused, "request" | "frame">, page = ""): number[] {
    const hosts = [hostOf(request.url), hostOf(saidFrom(request)), this.frames.get(frame)?.host ?? "", this.frames.get(page)?.host ?? ""];
    return [...this.sites].filter(([site]) => hosts.some((host) => isWithin(host, site))).map(([, used]) => used);
  }

  /* ---------- What wasn't agreed to ---------- */

  private hash = (what: string): string => createHmac("sha256", this.salt).update(what).digest("base64");

  /** What's only read is kept too when its address sounds like it does something. */
  refuses(requests: readonly PageRequest[], page: string, why: Why): void {
    const at = this.siteOf(page);
    let isNew = false;
    for (const request of requests) {
      if (isReading(request) && !addressSoundsFinal(request.url)) continue;
      const to = hostOf(request.url);
      const sites = [at, isWithin(to, at) ? "" : to].filter(Boolean);
      isNew = this.notes(this.hash(gistOf(request)), sites, this.hash(thingOf(request)), why) || isNew;
    }
    if (isNew) this.keep();
  }

  /** Something was pressed that says it does something, and the page sent nothing for it: it may have put it off. */
  owes(page: string): void {
    const site = this.siteOf(page);
    if (!site) return;
    const what = this.hash(`put off on ${site}`);
    if (this.notes(what, [site], what, "itself")) this.keep();
  }

  /** Whether that's new, and has to be written down. Some pages try again all the time. */
  private notes(gist: string, at: string[], thing: string, why: Why): boolean {
    const before = this.refused.get(gist);
    this.refused.delete(gist); // the newest last
    const sites = [...new Set([...(before?.sites ?? []), ...at])];
    const things = { ...before?.things, [thing]: strongest([why, ...(before?.things[thing] ? [before.things[thing]] : [])])! };
    for (const each of Object.keys(things).filter((each) => things[each] !== "no").slice(0, -MAX_THINGS)) delete things[each];
    const now: Refusal = { until: Date.now() + KEPT_MS, sites, things };
    this.refused.set(gist, now);
    for (const site of sites) if (!this.sites.has(site)) this.sites.set(site, 0);
    const isAside = ({ things: all }: Refusal) => strongest(Object.values(all)) === "itself";
    if (why === "itself" && !before) this.forgets(([, each]) => isAside(each) && each.sites[0] === sites[0], MAX_BY_ITSELF);
    if (this.refused.size > MAX_KEPT) this.forgets(([, each]) => isAside(each), MAX_KEPT / 2);
    if (this.refused.size > MAX_KEPT) this.forgets(() => true, MAX_KEPT);
    return !before || before.things[thing] !== things[thing] || before.sites.length < sites.length || before.until < now.until - 60 * 60_000;
  }

  /** The oldest of these, until so many are left. */
  private forgets(which: (each: [string, Refusal]) => boolean, most: number): void {
    const these = [...this.refused].filter(which);
    for (const [gist] of these.slice(0, Math.max(these.length - most, 0))) this.refused.delete(gist);
  }

  /** Whether just this was refused before, or, after a no, something that differs from it by a small number only. */
  before(request: PageRequest): { why: Why; isSame: boolean } | null {
    if (this.refused.size === 0 || (isReading(request) && !addressSoundsFinal(request.url))) return null;
    const things = this.refused.get(this.hash(gistOf(request)))?.things;
    const its = things?.[this.hash(thingOf(request))];
    if (its) return { why: its, isSame: true };
    return things && Object.values(things).includes("no") ? { why: "no", isSame: false } : null;
  }

  /** It may go after all: a person said yes to it, or did it themself. That says nothing about anything else that was refused there. */
  allows(requests: readonly PageRequest[]): void {
    let isOver = false;
    for (const request of requests) {
      const gist = this.hash(gistOf(request));
      const refusal = this.refused.get(gist);
      const thing = this.hash(thingOf(request));
      if (!refusal?.things[thing]) continue;
      delete refusal.things[thing];
      if (Object.keys(refusal.things).length === 0) this.refused.delete(gist);
      isOver = true;
    }
    if (isOver) this.keep();
  }

  /* ---------- What pages say all the time ---------- */

  /** A page sent this by itself, before the bot did anything on its site. */
  learns(paused: Pick<Paused, "request" | "frame">): void {
    const what = this.hash(beatOf(paused.request));
    const { site = "", document = "" } = this.frames.get(paused.frame) ?? {};
    const before = this.beats.get(what);
    const inOne = before?.document === document ? before.inOne + 1 : 1;
    this.beats.delete(what);
    this.beats.set(what, { site: before?.site ?? site, document, inOne, most: Math.max(before?.most ?? 0, inOne) });
    if (this.beats.size > MAX_KNOWN) this.beats.delete(this.beats.keys().next().value!);
  }

  /**
   * Whether the page said just that before the bot came, but for the time or a counter. For a press that says it does
   * something, once isn't enough: what a page did as it loaded, a press can do once more. `press`: null when there was none.
   */
  isBeat(paused: Pick<Paused, "request" | "frame">, press: { isFinal: boolean } | null): boolean {
    if (this.beats.size === 0) return false;
    const beat = this.beats.get(this.hash(beatOf(paused.request)));
    if (!beat || beat.site !== this.siteOf(paused.frame)) return false;
    if (!press) this.learns(paused);
    return !press?.isFinal || beat.most > 1;
  }

  /* ---------- The person ---------- */

  /**
   * What becomes of something the person's own page wants to send. What nobody refused goes. For the rest it takes a press
   * of theirs just before; and what they said no to, they're asked about there and then. "waits": there's no window to ask in.
   */
  theirs(paused: Paused, pressed: Pressed, telling: { typed: readonly string[]; secrets: readonly string[] }): "goes" | "asked" | "waits" | "refused" {
    const before = this.before(paused.request);
    if (!before) return "goes";
    if (Date.now() - pressed.at > THEIRS_MS) return "refused";
    if (before.why === "itself" || (before.why === "unanswered" && pressed.isBots)) {
      this.allows([paused.request]);
      return "goes";
    }
    if (!this.asks) return "waits";
    const gist = this.hash(gistOf(paused.request));
    // One question at a time, and one for a press: a page that keeps trying gets no second one.
    if (this.asking || (this.answered.get(gist) ?? 0) >= pressed.at) return "refused";
    this.answered.set(gist, pressed.at);
    void this.asksThem(this.asks, paused, before.why === "unanswered" ? "open" : before.isSame ? "this" : "alike", telling);
    return "asked";
  }

  private async asksThem(asks: AskAgain, paused: Paused, before: Again["before"], telling: { typed: readonly string[]; secrets: readonly string[] }): Promise<void> {
    const asking = (this.asking = { tab: paused.tab, gone: new AbortController() });
    try {
      const sending = sendingOf(paused.request, { ...telling, budget: CARD_BYTES });
      const isYes = await asks({ before, what: `${sending.method} ${sending.address.replace(/^\w+:\/\//, "")}`, sending, over: await this.windowOf(paused.tab) }, asking.gone.signal);
      if (!isYes || asking.gone.signal.aborted) return this.chrome.fails(paused);
      this.allows([paused.request]);
      await this.chrome.goes(paused);
    } catch (error) {
      console.warn("[botdesk] The person couldn't be asked:", error);
      this.chrome.fails(paused);
    } finally {
      this.asking = null;
    }
  }

  private async windowOf(tab: string): Promise<Again["over"]> {
    const { bounds } = (await this.chrome.send("Browser.getWindowForTarget", { targetId: tab }).catch(() => ({}))) as { bounds?: { left?: number; top?: number; width?: number; height?: number; windowState?: string } };
    if (!bounds || bounds.windowState === "minimized" || !bounds.width || !bounds.height) return null;
    return { x: bounds.left ?? 0, y: bounds.top ?? 0, width: bounds.width, height: bounds.height };
  }

  /* ---------- What's written down ---------- */

  private keep(): void {
    if (!this.file) return;
    const sites = new Set([...this.refused.values()].flatMap((each) => each.sites));
    const beats = [...this.beats].filter(([, { site }]) => sites.has(site)).slice(-MAX_KEPT);
    try {
      writeFileSync(this.file, JSON.stringify({ salt: this.salt, refused: Object.fromEntries(this.refused), beats: Object.fromEntries(beats.map(([what, { site }]) => [what, site])) }));
    } catch (error) {
      console.warn("[botdesk] What wasn't agreed to couldn't be written down:", error);
    }
  }

  private read(): void {
    if (!this.file) return;
    try {
      const { salt, refused, beats } = JSON.parse(readFileSync(this.file, "utf8")) as { salt: string; refused: Record<string, Refusal>; beats: Record<string, string> };
      if (typeof salt !== "string") return;
      this.salt = salt;
      for (const [gist, refusal] of Object.entries(refused)) {
        if (refusal.until < Date.now()) continue;
        this.refused.set(gist, refusal);
        for (const site of refusal.sites) this.sites.set(site, 0);
      }
      for (const [what, site] of Object.entries(beats)) this.beats.set(what, { site, document: "", inOne: 0, most: 1 });
    } catch {
      // none yet
    }
  }

  /* ---------- What no tab of the bot's has ---------- */

  takesTab = (): boolean => false;
  leftOver = (tab: NewTab): void => this.own.opens(tab);
  meets = (tab: string, session: string): void => this.own.meets(tab, session);

  /** From here on this tab sends nothing. */
  closes(tab: string): void {
    this.closed.add(tab);
  }

  /** What a closed tab still sends, what a worker sends by itself, and what the person's own tabs do. */
  claims(paused: Paused): number {
    if (this.closed.has(paused.tab)) return Number.MAX_SAFE_INTEGER;
    return !isReading(paused.request) || (paused.isPage && this.own.has(paused.tab) && this.isHeld(paused)) ? 1 : 0;
  }

  takesRequest(paused: Paused): void {
    const { tab, request, frame, isPage, type } = paused;
    const page = this.frames.get(tab)?.url ?? this.frames.get(frame)?.url ?? "";
    const fate = (): Fate => (!isPage && this.isBeat(paused, null) ? "goes" : fateOf({ request, isPage, type, page }, { isPersons: false, isFree: false, press: null }));
    if (this.closed.has(tab)) {
      // Nobody was asked, and it may try again when it's opened.
      if (this.isHeld(paused, tab) && fate() === "refused") this.refuses([request], frame, "itself");
      return this.chrome.fails(paused);
    }
    if (isReading(request)) return void this.own.goesTo(paused, page).then(() => this.chrome.goes(paused));
    const used = this.heldBy(paused, tab);
    const { at, pressed } = this.own.last(tab);
    if (used.length === 0) {
      if (Date.now() - at > PRESS_MS) this.learns(paused);
      return void this.chrome.goes(paused);
    }
    // They did something there since the bot last did on that site. What comes right after the bot's press is the bot's.
    const last = Math.max(...used);
    if (at > last && Date.now() - last > BOTS_MS) {
      const { typed } = this.own;
      const becomes = this.theirs(paused, { at: pressed, isBots: false }, { typed: typed.said(false), secrets: typed.said(true) });
      if (becomes === "goes") return void this.chrome.goes(paused);
      if (becomes !== "asked") this.chrome.fails(paused);
      return;
    }
    const becomes = fate();
    if (becomes === "goes") return void this.chrome.goes(paused);
    if (becomes === "refused") this.refuses([request], frame, "itself");
    this.chrome.fails(paused);
  }
}
