/*
 * What nobody agreed to in one bot's browser (ADR 0064). While something is open on a site, all that would change something
 * there asks, also after the browser was closed. Only a yes to exactly the same ends it, or the person, when they want to
 * be asked no more on that site. What pages repeat by themselves goes on, as long as it's exactly that.
 */
import { createHmac, randomBytes } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { exactOf, isReading, isWithin, lookOf, roughly, timelessOf, type Look, type PageRequest } from "./sending";

/** Beside the sign-ins of its browser. */
export const MATTERS_FILE = "BotDesk held sites.json";
const KEPT_MS = 30 * 24 * 60 * 60_000;
const MAX_KEPT = 1_000;
/** Of one site, how much that nobody was asked about. */
const MAX_BY_ITSELF = 50;
const MAX_KNOWN = 2_000;

/** Why something is open: someone said no; a person saw it, or would have, and did something else first; or the page wanted to by itself. The strongest first. */
const WHYS = ["no", "unanswered", "itself"] as const;
export type Why = (typeof WHYS)[number];
const strongest = (whys: readonly Why[]): Why | null => WHYS.find((why) => whys.includes(why)) ?? null;

interface Matter {
  why: Why;
  /** The site it's from first, then where it goes. */
  sites: string[];
  until: number;
  /** What's like it, as a hash: the same but for the time it's sent at, or, when it only reads, for numbers. */
  alike: string;
  /** What it looks like; not written down. */
  look?: Look;
}

/** What a page sent by itself: from which site, and how often in one page. */
interface Beat {
  site: string;
  document: string;
  inOne: number;
  isRegular: boolean;
}

export class Matters {
  /** By a hash of all that's in it. */
  private readonly all = new Map<string, Matter>();
  private readonly beats = new Map<string, Beat>();
  /** Nothing in the file says what was refused: a short code could be guessed from a bare hash. */
  private salt = randomBytes(16).toString("base64");

  /** `file`: null for as long as the browser is open. */
  constructor(private readonly file: string | null) {
    this.read();
  }

  /** Where something is open. */
  get sites(): string[] {
    return [...new Set([...this.all.values()].flatMap(({ sites }) => sites))];
  }

  /** Why anything is open on one of these. */
  whyOn = (sites: readonly string[]): Why | null => strongest([...this.all.values()].filter((each) => each.sites.some((site) => sites.includes(site))).map(({ why }) => why));

  refuses(request: PageRequest, sites: string[], why: Why): void {
    // One that Chrome doesn't have all of is like no other, so no yes ends it.
    const exact = exactOf(request) ?? randomBytes(16).toString("base64");
    this.notes(this.hash(exact), { why, sites, alike: this.hash(alikeOf(request) ?? exact), look: lookOf(request) });
  }

  /** Something may have been put off there: nobody knows what. */
  owes = (site: string): void => this.notes(this.hash(`put off on ${site}`), { why: "itself", sites: [site], alike: "" });

  private notes(key: string, { why, sites, ...more }: Omit<Matter, "until">): void {
    const before = this.all.get(key);
    const now: Matter = { ...more, why: strongest([why, ...(before ? [before.why] : [])])!, sites: [...new Set([...(before?.sites ?? []), ...sites])], until: Date.now() + KEPT_MS };
    this.all.delete(key); // the newest last
    this.all.set(key, now);
    if (!before && why === "itself") this.leaves((each) => each.why === "itself" && each.sites[0] === sites[0], MAX_BY_ITSELF);
    this.leaves(() => true, MAX_KEPT);
    // Some pages try again all the time.
    if (!before || before.why !== now.why || before.sites.length < now.sites.length || before.until < now.until - 60 * 60_000) this.keep();
  }

  /** Only so many of these: the newest. */
  private leaves(which: (each: Matter) => boolean, most: number): void {
    const these = [...this.all].filter(([, each]) => which(each));
    for (const [key] of these.slice(0, Math.max(these.length - most, 0))) this.all.delete(key);
  }

  /** Why just this is open: to the letter (`isExact`), but for its time, or with something more in it. That may be a guess: it only ever asks or refuses. */
  before(request: PageRequest): { why: Why; isExact: boolean } | null {
    if (this.all.size === 0) return null;
    const exact = exactOf(request);
    const same = exact === null ? undefined : this.all.get(this.hash(exact));
    if (same) return { why: same.why, isExact: true };
    const [alike, look] = [this.hash(alikeOf(request) ?? ""), lookOf(request)];
    const why = strongest([...this.all.values()].filter((each) => each.alike === alike || (each.look && isWithin(each.look, look))).map((each) => each.why));
    return why && { why, isExact: false };
  }

  /** A person said yes to it. That ends a no to exactly this, and to nothing else. */
  agrees(requests: readonly PageRequest[]): void {
    const ended = requests.map(exactOf).filter((exact) => exact !== null && this.all.delete(this.hash(exact)));
    if (ended.length > 0) this.keep();
  }

  /** They don't want to be asked on this site any more. */
  stopsAsking(site: string): void {
    this.leaves(({ sites }) => sites.includes(site), 0);
    this.keep();
  }

  /** A page sent this by itself, before the bot did anything on its site. */
  learns(request: PageRequest, site: string, document: string): void {
    const timeless = timelessOf(request);
    if (timeless === null) return;
    const key = this.hash(timeless);
    const before = this.beats.get(key);
    const inOne = before?.document === document ? before.inOne + 1 : 1;
    this.beats.delete(key);
    this.beats.set(key, { site: before?.site ?? site, document, inOne, isRegular: before?.isRegular === true || inOne > 1 });
    if (this.beats.size > MAX_KNOWN) this.beats.delete(this.beats.keys().next().value!);
  }

  /** Whether a page there had repeated exactly this before the bot came, but for the time it's sent at. `wrote`: what the bot typed. */
  isRegular(request: PageRequest, site: string, wrote: readonly string[]): boolean {
    const timeless = this.beats.size > 0 ? timelessOf(request, wrote) : null;
    const beat = timeless === null ? undefined : this.beats.get(this.hash(timeless));
    return beat?.isRegular === true && beat.site === site;
  }

  private hash = (what: string): string => createHmac("sha256", this.salt).update(what).digest("base64");

  private keep(): void {
    if (!this.file) return;
    const { sites } = this;
    const beats = [...this.beats].filter(([, { site, isRegular }]) => isRegular && sites.includes(site)).slice(-MAX_KEPT);
    const refused = [...this.all].map(([key, { look: _, ...each }]) => [key, each]);
    try {
      writeFileSync(this.file, JSON.stringify({ salt: this.salt, refused: Object.fromEntries(refused), beats: Object.fromEntries(beats.map(([key, { site }]) => [key, site])) }));
    } catch (error) {
      console.warn("[botdesk] What wasn't agreed to couldn't be written down:", error);
    }
  }

  private read(): void {
    if (!this.file) return;
    try {
      const { salt, refused, beats } = JSON.parse(readFileSync(this.file, "utf8")) as { salt: string; refused: Record<string, Matter>; beats: Record<string, string> };
      if (typeof salt !== "string") return;
      this.salt = salt;
      for (const [key, each] of Object.entries(refused)) if (each.until > Date.now()) this.all.set(key, each);
      for (const [key, site] of Object.entries(beats)) this.beats.set(key, { site, document: "", inOne: 0, isRegular: true });
    } catch {
      // none yet
    }
  }
}

const alikeOf = (request: PageRequest): string | null => (isReading(request) ? roughly(lookOf(request)) : timelessOf(request));
