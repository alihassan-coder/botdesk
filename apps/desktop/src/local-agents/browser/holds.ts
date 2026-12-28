/*
 * Which sites hold back what their pages want to send, in one bot's browser (ADR 0064): from the bot's first press or
 * typing there, in every tab of it, the person's own included, and wherever something is open (`Matters`). And what no tab
 * of the bot's has: the person's tabs, workers, and tabs that closed.
 */
import { Questions, type AskAgain, type Telling } from "./again";
import type { Chrome, NewTab, Paused, Taker } from "./chrome";
import { Habits } from "./habits";
import { Matters, type Why } from "./matters";
import { OwnTabs } from "./person";
import { isReading, lookOf, saidFrom, type PageRequest } from "./sending";
import { fateOf, type Fate } from "./steps";
import { addressSoundsFinal } from "./words";

/** How long after a press what a page sends still comes of it. After that it's the page's own idea. */
export const PRESS_MS = 15_000;
/** How long after the person's own press what the page sends can come of it, on a site where something is open. */
const THEIRS_MS = 5_000;
/** How long after the bot's press what its site sends is the bot's, also when the person does something meanwhile. */
export const BOTS_MS = 3_000;

interface Within {
  host: string;
  /** The domain someone registered: "example.com" for shop.example.com, as Chrome's own list has it. */
  site: string;
  url: string;
  /** The browser's own mark for the document in it. */
  document: string;
}

/** The person's last press in a tab, and whether it was on what the bot had pressed there. */
export interface Pressed {
  at: number;
  isBots: boolean;
}

const hostOf = (url: string): string => (URL.canParse(url) ? new URL(url).hostname : "");
const isOn = (host: string, site: string): boolean => host !== "" && (host === site || host.endsWith(`.${site}`));

export class Holds implements Taker {
  /** The sites the bot did something on, and when it last did. */
  private readonly used = new Map<string, number>();
  /** The tabs that are closing or closed, and not by the person. */
  private readonly closed = new Set<string>();
  private readonly frames = new Map<string, Within>();
  /** What nobody agreed to. */
  readonly matters: Matters;
  private readonly questions: Questions | null;
  readonly own: OwnTabs;
  /** What pages send all the time by how it looks: nobody is asked about that. */
  readonly habits = new Habits();

  /** `file`: where it's kept what's open, beside the sign-ins; null for as long as the browser is open. `asks`: null where nobody sees a window. */
  constructor(
    private readonly chrome: Chrome,
    file: string | null = null,
    asks: AskAgain | null = null,
  ) {
    this.matters = new Matters(file);
    this.own = new OwnTabs(chrome);
    this.questions = asks && new Questions(chrome, asks, this);
    chrome.onNew(this);
    chrome.on(({ method, params }) => {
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
    if (site) this.used.set(site, Date.now());
    this.goesOn();
  }
  /** The bot does something: the person may be asked again. */
  goesOn = (): void => this.questions?.goesOn();

  siteOf = (frame: string): string => this.frames.get(frame)?.site ?? "";

  /** Whether it has to do with a site that holds: it goes there, or comes from there. `page`: the frame of the page it's in. */
  isHeld = (paused: Pick<Paused, "request" | "frame">, page = ""): boolean => this.of(paused, page, [...this.used.keys(), ...this.matters.sites]).length > 0;

  /** Which of these sites it goes to or comes from. */
  private of({ request, frame }: Pick<Paused, "request" | "frame">, page: string, sites: Iterable<string>): string[] {
    const hosts = [hostOf(request.url), hostOf(saidFrom(request)), this.frames.get(frame)?.host ?? "", this.frames.get(page)?.host ?? ""];
    return [...sites].filter((site) => hosts.some((host) => isOn(host, site)));
  }

  /* ---------- What's open ---------- */

  /** What's only read counts when a person saw it on a card, or its address sounds like it does something. */
  refuses(requests: readonly PageRequest[], page: string, why: Why): void {
    const at = this.siteOf(page);
    for (const request of requests) {
      if (why === "itself" && isReading(request) && !addressSoundsFinal(request.url)) continue;
      const to = hostOf(request.url);
      this.matters.refuses(request, [at, isOn(to, at) ? "" : to].filter(Boolean), why);
    }
  }

  /** Something was pressed that says it does something, and what the page wrote down for it wasn't in anything it sent: it may have put it off. */
  owes(page: string): void {
    const site = this.siteOf(page);
    if (site) this.matters.owes(site);
  }

  before = (request: PageRequest): ReturnType<Matters["before"]> => this.matters.before(request);
  agrees = (requests: readonly PageRequest[]): void => this.matters.agrees(requests);
  stopsAsking = (site: string): void => this.matters.stopsAsking(site);

  /** Why anything is open on the sites it has to do with. */
  isOpen = (paused: Pick<Paused, "request" | "frame">, page = ""): Why | null => this.matters.whyOn(this.of(paused, page, this.matters.sites));

  /** Of the sites it has to do with, those where something is open; its own when there's none. */
  sitesOf(paused: Paused): string[] {
    const sites = this.of(paused, paused.tab, this.matters.sites);
    return sites.length > 0 ? sites : [this.siteOf(paused.tab)];
  }

  /** A page sent this by itself, before the bot did anything on its site. */
  learns({ request, frame }: Pick<Paused, "request" | "frame">): void {
    const { site = "", document = "" } = this.frames.get(frame) ?? {};
    this.matters.learns(request, site, document);
  }

  /** Whether a page there had repeated exactly this before the bot came, but for the time it's sent at. `wrote`: what the bot typed. */
  isRegular = ({ request, frame }: Pick<Paused, "request" | "frame">, wrote: readonly string[]): boolean => this.matters.isRegular(request, this.siteOf(frame), wrote);

  /* ---------- The person ---------- */

  /**
   * What becomes of something the person's own page wants to send. Where nothing is open it goes. Else they're asked there
   * and then, for one real press of theirs, about all that it brings up. "waits": there's no window to ask in.
   */
  theirs(paused: Paused, pressed: Pressed, telling: Telling, wrote: readonly string[] = []): "goes" | "asked" | "waits" | "refused" {
    const { tab, request } = paused;
    const before = this.before(request);
    if (!(isReading(request) ? before : this.isOpen(paused, tab))) return "goes";
    if (before?.isExact && before.why === "unanswered" && pressed.isBots && Date.now() - pressed.at < THEIRS_MS) {
      this.agrees([request]); // it's what the bot had pressed, and now they pressed it themself
      return "goes";
    }
    const fate = this.byItself(paused, wrote);
    if (fate === "goes") return fate;
    if (fate === "quietly" || (!before?.isExact && this.habits.has(lookOf(request)))) return "refused";
    if (Date.now() - Math.max(pressed.at, this.questions?.agreed(tab) ?? 0) > THEIRS_MS) return "refused";
    if (!this.questions) return "waits";
    return this.questions.takes(paused, telling) ? "asked" : "refused";
  }

  /** What becomes of it when nobody did anything for it. */
  private byItself(paused: Paused, wrote: readonly string[]): Fate {
    const { request, isPage, type, frame, tab } = paused;
    if (this.before(request)) return "refused";
    if (!isPage && this.isRegular(paused, wrote)) return "goes";
    const page = this.frames.get(tab)?.url ?? this.frames.get(frame)?.url ?? "";
    return fateOf({ request, isPage, type, page }, { isPersons: false, isFree: false, press: null });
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
    return !isReading(paused.request) || (this.own.has(paused.tab) && ((paused.isPage && this.isHeld(paused)) || this.before(paused.request))) ? 1 : 0;
  }

  takesRequest(paused: Paused): void {
    const { tab, request, frame, isPage } = paused;
    if (this.closed.has(tab)) {
      // Nobody was asked, and it may try again when it's opened.
      if (this.isHeld(paused, tab) && this.byItself(paused, []) === "refused") this.refuses([request], frame, "itself");
      return this.chrome.fails(paused);
    }
    // An address they typed themself is a press of theirs.
    if (isPage && isReading(request)) return void this.own.goesTo(paused, this.frames.get(tab)?.url ?? "").then(() => this.judges(paused));
    this.judges(paused);
  }

  private judges(paused: Paused): void {
    const { tab, request, frame } = paused;
    const goes = () => void this.chrome.goes(paused);
    if (isReading(request) && !this.before(request)) return goes();
    const { at, pressed } = this.own.last(tab);
    if (!this.isHeld(paused, tab)) {
      if (Date.now() - at > PRESS_MS) {
        this.learns(paused);
        this.habits.saw(lookOf(request), this.frames.get(frame)?.document ?? "");
      }
      return goes();
    }
    // They did something there since the bot last did on that site. What comes right after the bot's press is the bot's.
    const last = Math.max(0, ...this.of(paused, tab, this.used.keys()).map((site) => this.used.get(site)!));
    const { typed } = this.own;
    const isTheirs = at > last && Date.now() - last > BOTS_MS;
    const becomes = isTheirs ? this.theirs(paused, { at: pressed, isBots: false }, { typed: typed.said(false), secrets: typed.said(true) }) : this.byItself(paused, []);
    if (becomes === "goes") return goes();
    if (becomes === "asked") return;
    if (becomes === "refused" && !isTheirs) this.refuses([request], frame, "itself");
    this.chrome.fails(paused);
  }
}
