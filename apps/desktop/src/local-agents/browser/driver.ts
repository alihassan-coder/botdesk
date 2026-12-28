/*
 * What the tools of the bots' browser need of a window (ADR 0058, 0064), and how they find an element there again. The
 * window itself is in `window.ts`; the tools are in `tools.ts` and `fill.ts`.
 */
import { samePlace, type Found, type Listed, type Notice, type PageView, type Place } from "./page";
import type { Sending, Through } from "./sending";
import type { Press } from "./steps";

/** What a step may lead to. Never into the person's own network, unless one of these sites is in it. */
export interface Reach {
  /** The sites it was asked about. */
  sites: string[];
  /** A person agreed to this very step, or nothing from outside could have led to it: then it goes where it leads. */
  elsewhere: boolean;
  /** The address it was asked with. Any other that does something by being opened is asked about by itself. */
  address: string;
  /** It was asked as final: then it may end at an address for that on those sites. */
  isFinal: boolean;
}

/** Something that's pressed. */
export interface Step extends Press {
  /** For people, in BotDesk's words: 'Click the "Place order" button'. */
  title: string;
  /** All that's written on it, and around it in its row, card or dialog: the page's words. */
  words: string;
  where: string;
}

/** What someone said no to before: this, or something else on its site. */
export type Before = "this" | "site";

/** What a page wants to send, and won't until a person has seen it. */
export interface Waiting extends Pick<Step, "title" | "words" | "where"> {
  /** The page it's from. */
  address: string;
  sends: (Sending & { through: Through | null })[];
  /** What the page asked before that, like "Are you sure?". It got a yes, so that it would say what it wants. */
  asks: string;
  /** Someone said no before: to this, or to something else on its site. No rule lets it go then. */
  before?: Before;
  /** Aborted when the person does something in the window meanwhile: then it's dropped, whatever is answered. */
  dropped: AbortSignal;
  /** The window as it was when it was pressed: a PNG. */
  picture: Buffer | null;
  /** What was asked about it, and in which call, once it was. */
  asked?: { call: string; question: BrowseAsk };
}

/** A file a page gave, before it's kept. */
export interface GivenFile {
  name: string;
  size: string;
  /** The site it's from. */
  site: string;
  /** Puts it into the bot's working folder: its path there. */
  keep(): Promise<string>;
  drop(): Promise<void>;
  asked?: { call: string; question: BrowseAsk };
}

/** What the window can do. What goes wrong is a BrowserProblem, in words for the agent. */
export interface BrowserDriver {
  /** Of the page that's open; null when none is. */
  place(): Place | null;
  /** Why the bot can't use the window now: the person does. "" when it can. */
  taken(): string;
  /** Called when a step was allowed, before it's done. It holds until the next one: a page can go on long after a click. */
  keepTo(reach: Reach): void;
  /** `isNew`: in a tab of its own. `asks`: what the page wants to send to load waits for a person, like after a press. */
  open(url: string, isNew: boolean, asks: boolean): Promise<void>;
  /** Goes to a link's address from its page, as a click on it would. */
  follow(url: string, from: Place): Promise<void>;
  /** The page as it is now. Gives its elements new numbers. */
  view(): Promise<PageView>;
  /** What can be used on it now, under new numbers. */
  list(): Promise<Listed[]>;
  /** Looks closely at the element with this number, and brings it into view; null when it's gone. */
  inspect(ref: number): Promise<Found | null>;
  /** The cookie notice it's in; null when it's in none. Its buttons get numbers too. */
  notice(ref: number): Promise<Notice | null>;
  /**
   * These do nothing unless the page and the element are still what was looked at. What the page wants to send for it
   * waits (`waits`); with no `press` it's refused at once.
   */
  click(what: Found, press: Step | null): Promise<void>;
  /** Types into the field, in place of what's there. `enter`: and presses Enter. */
  type(what: Found, text: string, enter: Step | null): Promise<void>;
  pick(what: Found, option: string, press: Step | null): Promise<void>;
  /** Once the page is quiet again. Numbers stay what they are. */
  rests(): Promise<void>;
  /** What the page wants to send for what was done. Null when it's quiet, and wants nothing more. */
  waits(): Promise<Waiting | null>;
  /** The same, of what an earlier call left. */
  readonly left: Waiting | null;
  /** Something came after the last call was over: a request, or a file. */
  readonly isLate: boolean;
  /** Sends just that, or none of it. False when the page didn't wait for it: then nothing was sent. */
  answers(yes: boolean): Promise<boolean>;
  /** Nobody answered. It isn't sent, and nobody said no. */
  drops(): void;
  /** How often this site didn't wait. */
  readonly givenUp: number;
  /** The files a page gave for what was done. */
  readonly files: GivenFile[];
  /** Whether an address leads into the person's own network: by its name, or by where this computer finds that name. */
  leadsInside(url: string): Promise<boolean>;
  /** The page before this one, and whether the bot was there; null when there's none. */
  before(): Promise<{ address: string; isKnown: boolean } | null>;
  back(): Promise<void>;
  /** A picture of the page, saved in the working folder: its path there. */
  picture(): Promise<string>;
  /** Brings the window to the front, for the person. */
  show(): Promise<void>;
  /** The text without what the person typed in the window themself. */
  hides(text: string): string;
  /** Says something with the next page the agent reads. */
  tell(note: string): void;
}

export class BrowserProblem extends Error {}
/** One that's sure: nothing was done. Of anything else that goes wrong once a step began, nobody can say that (ADR 0004). */
export class NothingDone extends BrowserProblem {}
/** What the bot hears then, so that it doesn't order twice. */
export const mayBeDone = (error: unknown): BrowserProblem =>
  new BrowserProblem(`${error instanceof BrowserProblem ? error.message : "The browser on this computer didn't answer."} What you did just before may have been done all the same: look at the page, or where it would show, before you do it again.`);

/**
 * `open`: an address the agent wrote. `search`: words it sends to a site's search. `read`: what's there by itself, a link
 * of the page, or a press that sends nothing. `type`: words go into the page. `final`: an address that does something by
 * being opened. `send`: what the page wants to send, held until it's answered. `save`: a file of the page. `person`:
 * nothing to allow, the person is needed in the window.
 */
export type BrowseKind = "open" | "search" | "read" | "type" | "final" | "send" | "save" | "person";

export interface BrowseAsk {
  kind: BrowseKind;
  /** The site it's about: "shop.example.com". */
  site: string;
  /** For people, in BotDesk's words: 'Click the "Place order" button'. */
  title: string;
  /** The page it happens on, or the one that's opened. */
  address: string;
  /** All that's written on what was pressed, in the page's words. */
  pressed?: string;
  /** What's written around what's used, on that page: its row, card or dialog. */
  where?: string;
  /** What's typed, when something is. */
  text?: string;
  /** Where the link stands that's followed: on a page, or among a search engine's results. */
  link?: "page" | "results";
  /** What's filled in. */
  filled?: { label: string; value: string }[];
  /** What the page wants to send. */
  sends?: Waiting["sends"];
  /** Someone said no to that before, or to something else on that site. */
  refused_before?: Before;
  /** The page's own words before that. */
  the_page_asks?: string;
  /** Beside the question and not in it: it isn't what the yes is for. */
  picture?: Buffer;
}

export interface BrowseAnswer {
  allowed: boolean;
  /** When it's a no. */
  why?: string;
  /** When it's a yes: it may lead to other sites too (Reach). */
  elsewhere?: boolean;
  /** Nobody answered yet, and the turn ends until somebody does: the same call comes again then. */
  later?: boolean;
  /** When it's a no, but nobody's: it couldn't be asked. */
  isNobodys?: boolean;
  /** When it's a yes that needed nobody (Full access): then it's also for what no card could have shown. */
  unasked?: boolean;
}

/** Asks the server, and through it the person. Always answers. `dropped`: there's nothing to answer any more, also once it was answered "later". */
export type AskToBrowse = (ask: BrowseAsk, dropped?: AbortSignal) => Promise<BrowseAnswer>;

export const PRIVATE = "That's for the person to fill in (a password, a card or a code). Ask them with browser__ask_person.";
export const CHANGED = "The page changed meanwhile, so nothing was done. Read it again.";

export const cut = (text: string, most: number): string => (text.length > most ? `${text.slice(0, most).replace(/[\ud800-\udbff]$/, "").trimEnd()}…` : text);

/** What tells it from the others on the page that are like it. */
export const inRow = ({ row, isListed }: Found): string => (isListed && row.length > 0 ? `, in: ${cut(row.join(", "), 80)}` : "");

export const IN_THE_WAY: Record<Exclude<Found["blocked"], "">, (ref: number) => string> = {
  covered: (ref) => `[${ref}] is behind something else on the page, like a cookie notice. Close that first.`,
  frame: (ref) => `There's another page's window over [${ref}], so it isn't pressed: nobody could tell what that would do. Ask the person to do it with browser__ask_person.`,
  inner: (ref) => `[${ref}] is full of other buttons, so pressing it would press one of those. Use the one you mean by its own number, or ask the person with browser__ask_person.`,
};

/** Before anyone is asked about an option that isn't there. */
export function hasOption({ options }: Found, option: string): void {
  const plain = (text: string) => text.replace(/\s+/g, " ").trim().slice(0, 80).toLowerCase();
  if (options && !options.some((each) => plain(each) === plain(option))) throw new BrowserProblem(`It has no option "${option.slice(0, 80)}". It has: ${options.slice(0, 40).join(", ") || "none"}.`);
}

export async function find(driver: BrowserDriver, ref: number): Promise<Found> {
  const found = await driver.inspect(ref);
  if (!found) throw new BrowserProblem(`There's no [${ref}] on the page now. Read it again.`);
  return found;
}

/**
 * The same element, after a person took their time or others were filled in: under its number, or, on a page that was
 * drawn anew, the only one that's the same in all, its row included.
 */
export async function refind(driver: BrowserDriver, seen: Found): Promise<Found | null> {
  const isIt = (found: Found | null): found is Found => found?.about === seen.about && samePlace(found.place, seen.place) && found.isListed === seen.isListed && (!seen.isListed || found.row.join("\n") === seen.row.join("\n"));
  const found = await driver.inspect(seen.element.ref);
  if (isIt(found)) return found;
  const again: Found[] = [];
  for (const { ref } of (await driver.list()).filter(({ tag, name }) => tag === seen.element.tag && name === seen.element.name)) {
    const other = await driver.inspect(ref);
    if (isIt(other)) again.push(other);
  }
  return again.length === 1 ? again[0] : null;
}
