/*
 * What the person is asked over the bot's window when their own press brings something up on a site where something is
 * open (ADR 0064): one question for all that the press wants to send. It's the app that asks, not the page: what the
 * website wrote stands below, marked as that, and can't look like ours.
 */
import type { Chrome, Paused } from "./chrome";
import type { Why } from "./matters";
import { CARD_BYTES, sendingOf, type PageRequest, type Sending } from "./sending";

/** What one press brings about comes within this time: until nothing more came for a moment. */
const TOGETHER_MS = 400;
const GATHER_MS = 1_500;
/** A yes that comes faster was a click on something else. */
const TOO_FAST_MS = 1_000;
const MAX_TRIES = 5;

export interface Again {
  /** "this": someone said no to it. "site": to something else there. "open": there's something nobody agreed to. */
  before: "this" | "site" | "open";
  site: string;
  /** All that the press wants to send. */
  sends: Sending[];
  /** Where the browser's window is on the screen; null when nobody knows. */
  over: { x: number; y: number; width: number; height: number } | null;
}
/** "stop": they don't want to be asked on this site any more. That sends nothing. */
export type Answer = "send" | "no" | "stop";
/** Asks them outside the page, at once. `gone`: the page or the browser closed. */
export type AskAgain = (question: Again, gone: AbortSignal) => Promise<Answer>;

export interface Telling {
  typed: readonly string[];
  secrets: readonly string[];
}

/** What's open, and what an answer changes about it (`Holds`). */
interface Keeper {
  before(request: PageRequest): { why: Why } | null;
  isOpen(paused: Paused, page: string): Why | null;
  sitesOf(paused: Paused): string[];
  agrees(requests: readonly PageRequest[]): void;
  refuses(requests: readonly PageRequest[], page: string, why: Why): void;
  stopsAsking(site: string): void;
}

export class Questions {
  /** `paused`: what's asked about next. */
  private asking: { tab: string; paused: Paused[]; gone: AbortController } | null = null;
  /** When they last agreed in a tab: what the page sends then is still for that press. */
  private readonly yeses = new Map<string, number>();
  /** Where they said "Don't send" since the bot last did something: nothing more is asked there. */
  private readonly quiet = new Set<string>();

  constructor(
    private readonly chrome: Chrome,
    private readonly asks: AskAgain,
    private readonly matters: Keeper,
  ) {
    chrome.on(({ method, params }) => {
      if (method === "closed" || (method === "Target.targetDestroyed" && params.targetId === this.asking?.tab)) this.asking?.gone.abort();
    });
  }

  goesOn = (): void => this.quiet.clear();
  agreed = (tab: string): number => this.yeses.get(tab) ?? 0;

  /** Whether it's asked about. There's one question at a time. */
  takes(paused: Paused, telling: Telling): boolean {
    const { tab } = paused;
    if (this.matters.sitesOf(paused).some((site) => this.quiet.has(site)) || (this.asking && this.asking.tab !== tab)) return false;
    if (this.asking) this.asking.paused.push(paused);
    else void this.asksAbout((this.asking = { tab, paused: [paused], gone: new AbortController() }), telling);
    return true;
  }

  private async asksAbout({ tab, paused, gone: { signal } }: NonNullable<Questions["asking"]>, telling: Telling): Promise<void> {
    let now: Paused[] = [];
    try {
      while (paused.length > 0 && !signal.aborted) {
        const until = Date.now() + GATHER_MS;
        for (let count = 0; count !== paused.length && Date.now() < until; await wait(TOGETHER_MS)) count = paused.length;
        now = paused.splice(0);
        const [requests, sites] = [now.map(({ request }) => request), [...new Set(now.flatMap((each) => this.matters.sitesOf(each)))]];
        const answer = await this.clearly(now, telling, sites, signal);
        if (answer === "send" && !signal.aborted) {
          this.yeses.set(tab, Date.now());
          this.matters.agrees(requests);
          await Promise.all(now.splice(0).map((each) => this.chrome.goes(each)));
          continue; // what came meanwhile is asked about by itself
        }
        const isNo = answer === "no" && !signal.aborted;
        this.matters.refuses(requests, tab, isNo ? "no" : "unanswered");
        for (const site of sites) {
          if (isNo) this.quiet.add(site);
          if (answer === "stop") this.matters.stopsAsking(site);
        }
        return;
      }
    } catch (error) {
      console.warn("[botdesk] The person couldn't be asked:", error);
    } finally {
      for (const each of [...now, ...paused]) this.chrome.fails(each);
      this.asking = null;
    }
  }

  /** A yes right as the question opens was meant for something else: then they're asked again. */
  private async clearly(paused: Paused[], telling: Telling, sites: string[], gone: AbortSignal): Promise<Answer> {
    const isNo = (why?: Why | null) => why === "no";
    const question: Again = {
      before: paused.some(({ request }) => isNo(this.matters.before(request)?.why)) ? "this" : paused.some((each) => isNo(this.matters.isOpen(each, each.tab))) ? "site" : "open",
      site: sites[0] ?? "",
      sends: paused.map(({ request }) => sendingOf(request, { ...telling, budget: Math.floor(CARD_BYTES / paused.length) })),
      over: await this.windowOf(paused[0].tab),
    };
    for (let tries = 0; tries < MAX_TRIES; tries++) {
      const since = Date.now();
      const answer = await this.asks(question, gone);
      if (answer !== "send" || gone.aborted || Date.now() - since >= TOO_FAST_MS) return answer;
    }
    return "no";
  }

  private async windowOf(tab: string): Promise<Again["over"]> {
    const { bounds } = (await this.chrome.send("Browser.getWindowForTarget", { targetId: tab }).catch(() => ({}))) as { bounds?: { left?: number; top?: number; width?: number; height?: number; windowState?: string } };
    if (!bounds || bounds.windowState === "minimized" || !bounds.width || !bounds.height) return null;
    return { x: bounds.left ?? 0, y: bounds.top ?? 0, width: bounds.width, height: bounds.height };
  }
}

/* ---------- In words ---------- */

/** The buttons, and what each means. "Don't send" is chosen by itself and with Escape. */
export const BUTTONS: readonly string[] = ["Send it", "Don't send", "Stop asking on this site"];
export const ANSWERS: readonly Answer[] = ["send", "no", "stop"];

const MAX_SENDS = 3;
const MAX_LINES = 6;
/** On one line, whatever the website wrote. */
const plain = (text: string, most: number): string => {
  const words = text.replace(/[\p{C}\p{Z}\s]+/gu, " ").trim();
  return words.length > most ? `${words.slice(0, most).trimEnd()}…` : words;
};

export function questionOf({ before, sends, site }: Again): { message: string; detail: string } {
  const message = {
    this: "You said no to this before. Send it now?",
    site: "You said no to something on this site before. Send this now?",
    open: "On this site there's something nobody agreed to yet. Send this now?",
  }[before];
  const lines = sends.slice(0, MAX_SENDS).flatMap(({ method, address, fields, unread }) => [
    plain(`${method} ${address.replace(/^\w+:\/\//, "")}`, 80),
    ...fields.slice(0, MAX_LINES).map(({ label, value, covered }) => `   ${plain(label, 40)}: ${covered ? "(not shown)" : plain(value, 80)}`),
    ...(fields.length > MAX_LINES ? [`   and ${fields.length - MAX_LINES} more`] : []),
    ...(unread ? [`   ${unread}`] : []),
  ]);
  if (sends.length > MAX_SENDS) lines.push(`and ${sends.length - MAX_SENDS} more`);
  return { message, detail: `What the website would send:\n${lines.join("\n")}\n\n"Stop asking" sends nothing now. From then on, what you do on ${plain(site, 60)} goes as in any browser, and so does what its pages still hold.` };
}

const wait = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));
