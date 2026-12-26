/*
 * Which sites hold back what their pages want to send, in one bot's browser (ADR 0064): from the bot's first press or
 * typing there, in every tab of it. What was refused isn't sent later in some other way either, and a site where that
 * happened starts so the next time the browser opens. And what a tab sends as it closes goes nowhere.
 */
import { readFileSync, writeFileSync } from "node:fs";
import type { Chrome, Paused, Taker } from "./chrome";
import { exactly, gistOf, isReading, saidFrom, type PageRequest } from "./sending";

/** How long a site where something was refused starts so. */
const KEPT_MS = 30 * 24 * 60 * 60_000;
const MAX_KEPT = 500;
const MAX_REFUSED = 2_000;

interface Within {
  host: string;
  /** The domain someone registered: "example.com" for shop.example.com, as Chrome's own list has it. */
  site: string;
}

const hostOf = (url: string): string => (URL.canParse(url) ? new URL(url).hostname : "");
const isWithin = (host: string, site: string): boolean => host !== "" && (host === site || host.endsWith(`.${site}`));

export class Holds implements Taker {
  private readonly sites = new Set<string>();
  /** What was refused: as it was, and what it comes to when a page only marks it anew. */
  private readonly refused = new Set<string>();
  /** The tabs that are closing or closed, and not by the person. */
  private readonly closed = new Set<string>();
  private readonly frames = new Map<string, Within>();
  /** Sites with something refused, and until when they start in this state. Only their names are kept. */
  private readonly kept = new Map<string, number>();

  /** `file`: where they're kept, beside the sign-ins; null for as long as the browser is open. */
  constructor(
    private readonly chrome: Chrome,
    private readonly file: string | null = null,
  ) {
    for (const [site, until] of read(file)) {
      this.kept.set(site, until);
      this.sites.add(site);
    }
    chrome.onNew(this);
    chrome.on(({ method, params }) => {
      if (method !== "Page.frameNavigated") return;
      const { id, url, domainAndRegistry } = params.frame as { id: string; url: string; domainAndRegistry?: string };
      const host = hostOf(url);
      this.frames.set(id, { host, site: domainAndRegistry || host });
      if (this.frames.size > 2_000) this.frames.delete(this.frames.keys().next().value!);
    });
  }

  /** The bot presses or types something on the page in this frame: from now on its site holds. */
  begins(frame: string): void {
    const site = this.frames.get(frame)?.site;
    if (site) this.sites.add(site);
  }

  /** Whether it has to do with a site that holds: it goes there, or comes from there. `page`: the frame of the page it's in. */
  isHeld({ request, frame }: Pick<Paused, "request" | "frame">, page = ""): boolean {
    const hosts = [hostOf(request.url), hostOf(saidFrom(request)), this.frames.get(frame)?.host ?? "", this.frames.get(page)?.host ?? ""];
    return [...this.sites].some((site) => hosts.some((host) => isWithin(host, site)));
  }

  refuses(requests: readonly PageRequest[], page: string): void {
    const at = this.frames.get(page)?.site ?? "";
    for (const request of requests) {
      if (isReading(request)) continue;
      for (const what of [exactly(request), gistOf(request)]) this.refused.add(what);
      const to = hostOf(request.url);
      for (const site of [at, isWithin(to, at) ? "" : to]) {
        if (!site) continue;
        this.sites.add(site);
        this.kept.delete(site); // the newest last
        this.kept.set(site, Date.now() + KEPT_MS);
      }
    }
    while (this.refused.size > MAX_REFUSED) this.refused.delete(this.refused.values().next().value!);
    this.keep();
  }

  /** Whether just this was refused before, or the same thing under another number or time. */
  wasRefused = (request: PageRequest): boolean => this.refused.has(gistOf(request));

  /** It may go after all: a person said yes to it, or did it themself. */
  allows(requests: readonly PageRequest[], page = ""): void {
    for (const request of requests) for (const what of [exactly(request), gistOf(request)]) this.refused.delete(what);
    if (!page) return;
    const hosts = [this.frames.get(page)?.host ?? "", ...requests.map(({ url }) => hostOf(url))];
    for (const site of [...this.kept.keys()]) if (hosts.some((host) => isWithin(host, site))) this.kept.delete(site);
    this.keep();
  }

  /** From here on this tab sends nothing. */
  closes(tab: string): void {
    this.closed.add(tab);
  }

  private keep(): void {
    if (!this.file) return;
    const kept = [...this.kept].slice(-MAX_KEPT);
    try {
      writeFileSync(this.file, JSON.stringify(Object.fromEntries(kept)));
    } catch (error) {
      console.warn("[botdesk] Which sites hold back what they send couldn't be saved:", error);
    }
  }

  /* ---------- What no tab of the bot's has ---------- */

  takesTab = (): boolean => false;
  meets(): void {}

  /** What a closed tab still sends, what a worker sends by itself, and in the person's own tabs only what was refused to the letter. */
  claims(paused: Paused): number {
    const { tab, request } = paused;
    if (this.closed.has(tab)) return Number.MAX_SAFE_INTEGER;
    if (isReading(request)) return 0;
    return (tab ? this.refused.has(exactly(request)) : this.isHeld(paused)) ? 1 : 0;
  }

  takesRequest(paused: Paused): void {
    this.chrome.fails(paused);
  }
}

function read(file: string | null): [string, number][] {
  if (!file) return [];
  try {
    const kept = JSON.parse(readFileSync(file, "utf8")) as Record<string, unknown>;
    return Object.entries(kept).filter((each): each is [string, number] => typeof each[1] === "number" && each[1] > Date.now());
  } catch {
    return []; // none yet
  }
}
