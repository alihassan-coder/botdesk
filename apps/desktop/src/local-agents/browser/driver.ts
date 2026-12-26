/*
 * What the tools of the bots' browser need of a window (ADR 0058), and how they find an element there again. The window
 * itself is in `window.ts`; the tools are in `tools.ts` and `fill.ts`.
 */
import { isSame, isSameAround, type Around, type Found, type Listed, type Notice, type PageView, type Place } from "./page";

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

/** What the window can do. What goes wrong is a BrowserProblem, in words for the agent. */
export interface BrowserDriver {
  /** Of the page that's open; null when none is. */
  place(): Place | null;
  /** Called when a step was allowed, before it's done. It holds until the next one: a page can go on long after a click. */
  keepTo(reach: Reach): void;
  open(url: string): Promise<PageView>;
  /** Goes to a link's address from its page, as a click on it would. */
  follow(url: string, from: Place): Promise<PageView>;
  /** The page as it is now. Gives its elements new numbers. */
  view(): Promise<PageView>;
  /** What can be used on it now, under new numbers. */
  list(): Promise<Listed[]>;
  /** Looks closely at the element with this number, and brings it into view; null when it's gone. */
  inspect(ref: number): Promise<Found | null>;
  /** The cookie notice it's in; null when it's in none. Its buttons get numbers too. */
  notice(ref: number): Promise<Notice | null>;
  /** What the page says around it. `again`: only a quick look, to compare; else it takes a moment, to see which numbers go on. */
  around(ref: number, again?: boolean): Promise<Around | null>;
  /**
   * These do nothing unless the page and the element are still what was looked at. `yes`: all that was on the card of a
   * final step, so an "Are you sure?" of the page that says no more is answered with yes. "": it wasn't final, so the
   * page may not send anything for it by going on. `unasked`: nobody was asked, so it may send nothing at all.
   */
  click(what: Found, yes: string, unasked?: Unasked): Promise<void>;
  /** Types into the field, in place of what's there. */
  type(what: Found, text: string, enter: boolean, yes: string): Promise<void>;
  /** Null when it was picked; else the options there are. */
  pick(what: Found, option: string, yes: string): Promise<string[] | null>;
  /** Once the page is quiet again. Numbers stay what they are. */
  rests(): Promise<void>;
  /** Whether an address leads into the person's own network: by its name, or by where this computer finds that name. */
  leadsInside(url: string): Promise<boolean>;
  back(): Promise<void>;
  /** Once the page is quiet again after something was done. */
  settled(): Promise<PageView>;
  /** A picture of the page, saved in the working folder: its path there. */
  picture(): Promise<string>;
  /** Brings the window to the front, for the person. */
  show(): Promise<void>;
}

/** Why nobody was asked: it's harmless as long as the page sends nothing, or it's the most private choice of a cookie notice. */
export type Unasked = "harmless" | "cookies";

export class BrowserProblem extends Error {}
/** One that's sure: nothing was done. Of anything else that goes wrong once a step began, nobody can say that (ADR 0004). */
export class NothingDone extends BrowserProblem {}
/** What the bot hears then, so that it doesn't order twice. */
export const mayBeDone = (error: unknown): BrowserProblem =>
  new BrowserProblem(`${error instanceof BrowserProblem ? error.message : "The browser on this computer didn't answer."} What you did just before may have been done all the same: look at the page, or where it would show, before you do it again.`);

/**
 * `open`: an address the agent wrote. `search`: words it sends to a site's search. `read`: what's there by itself.
 * `use`: clicks and types on the site. `final`: can't be taken back, or reaches others. `person`: nothing to allow, the
 * person is needed in the window.
 */
export type BrowseKind = "open" | "search" | "read" | "use" | "final" | "person";

export interface BrowseAsk {
  kind: BrowseKind;
  /** The site it's about: "shop.example.com". */
  site: string;
  /** For people: 'Click the "Place order" button'. */
  title: string;
  /** The page it happens on, or the one that's opened. */
  address: string;
  /** What's written around what's used, on that page: its row, card or dialog. */
  where?: string;
  /** What's typed, when something is. */
  text?: string;
  /** What it happens on, as the browser marks it: a yes counts for this document only. */
  document?: string;
  /** Where the link stands that's followed: on a page, or among a search engine's results. */
  link?: "page" | "results";
  /** All that goes along with it, whoever filled it in. */
  filled?: { label: string; value: string }[];
  /** What the page says around it. Named as the card calls it, like what isn't shown. */
  on_the_page?: string;
  not_shown?: string;
  /** What the bot pressed to get here, for a button of a dialog or a menu. */
  just_before?: string;
  /** What the page is known to ask then. */
  the_page_asks?: string;
}

export interface BrowseAnswer {
  allowed: boolean;
  /** When it's a no. */
  why?: string;
  /** When it's a yes: it may lead to other sites too (Reach). */
  elsewhere?: boolean;
  /** Nobody answered yet, and the turn ends until somebody does: the same call comes again then. */
  later?: boolean;
}

/** Asks the server, and through it the person. Always answers. */
export type AskToBrowse = (ask: BrowseAsk) => Promise<BrowseAnswer>;

export const PRIVATE = "That's for the person to fill in (a password, a card or a code). Ask them with browser__ask_person.";

export const cut = (text: string, most: number): string => (text.length > most ? `${text.slice(0, most).replace(/[\ud800-\udbff]$/, "").trimEnd()}…` : text);

/** What tells it from the others on the page that are like it. */
export const inRow = ({ row, isListed }: Found): string => (isListed && row.length > 0 ? `, in: ${cut(row.join(", "), 80)}` : "");

export const IN_THE_WAY: Record<Exclude<Found["blocked"], "">, (ref: number) => string> = {
  covered: (ref) => `[${ref}] is behind something else on the page, like a cookie notice. Close that first.`,
  frame: (ref) => `There's another page's window over [${ref}], so it isn't pressed: nobody could tell what that would do. Ask the person to do it with browser__ask_person.`,
  inner: (ref) => `[${ref}] is full of other buttons, so pressing it would press one of those. Use the one you mean by its own number, or ask the person with browser__ask_person.`,
};

export const noOption = (option: string, options: string[]): string => `It has no option "${option.slice(0, 80)}". It has: ${options.slice(0, 40).join(", ") || "none"}.`;
/** Before anyone is asked about an option that isn't there. */
export function hasOption({ options }: Found, option: string): void {
  const plain = (text: string) => text.replace(/\s+/g, " ").trim().slice(0, 80).toLowerCase();
  if (options && !options.some((each) => plain(each) === plain(option))) throw new BrowserProblem(noOption(option, options));
}

export async function find(driver: BrowserDriver, ref: number): Promise<Found> {
  const found = await driver.inspect(ref);
  if (!found) throw new BrowserProblem(`There's no [${ref}] on the page now. Read it again.`);
  return found;
}

/**
 * The same element, after a person took their time: under its number, or, on a page that was drawn anew, the only one
 * that's the same in all, its row included. `alone`: whatever else is filled in there, when nothing of that is sent.
 */
export async function refind(driver: BrowserDriver, seen: Found, around: Around | null, alone = false): Promise<Found | null> {
  const isIt = async (found: Found | null): Promise<boolean> => found !== null && isSame(alone ? { ...seen, along: found.along } : seen, found, around !== null) && (!around || isSameAround(around, await driver.around(found.element.ref, true)));
  const kept = (found: Found | null) => (found && around && seen.isListed ? { ...found, row: around.words } : found);
  const found = await driver.inspect(seen.element.ref);
  if (await isIt(found)) return kept(found);
  const again: number[] = [];
  for (const { ref } of (await driver.list()).filter(({ tag, name }) => tag === seen.element.tag && name === seen.element.name)) {
    if (await isIt(await driver.inspect(ref))) again.push(ref);
  }
  return again.length === 1 ? kept(await driver.inspect(again[0])) : null;
}
