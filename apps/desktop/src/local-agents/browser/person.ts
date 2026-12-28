/*
 * The person in a bot's browser (ADR 0064): what they typed there, which stays in this app, and the tabs they opened
 * themself beside the bot's, with when they last did something in each.
 */
import type { CdpEvent, Chrome, NewTab, Paused } from "./chrome";
import { TELL, WATCH, type Told } from "./scripts";
import { soundsLikeCode, soundsPrivate } from "./words";

/** The world the app's own scripts run in, where a page can't look. */
export const WORLD = "botdesk";

/** Hears from then on what a person does in a page. */
export async function watches(chrome: Chrome, session: string): Promise<void> {
  await Promise.all([
    chrome.send("Runtime.enable", {}, session),
    chrome.send("Runtime.addBinding", { name: TELL, executionContextName: WORLD }, session),
    chrome.send("Page.addScriptToEvaluateOnNewDocument", { source: WATCH, worldName: WORLD, runImmediately: true }, session),
  ]);
}

/** A page that a site's own worker answers for would come without its request being seen. Chrome only heeds this while it tells of the network, and nothing of that is kept. */
export async function seesAll(chrome: Chrome, session: string): Promise<void> {
  await Promise.all([
    chrome.send("Network.enable", { maxTotalBufferSize: 0, maxResourceBufferSize: 0 }, session),
    chrome.send("Network.setBypassServiceWorker", { bypass: true }, session),
  ]);
}

/** What they typed, by field, the last at the end. */
export class Typed {
  private readonly all = new Map<string, { said: string[]; isSecret: boolean }>();

  /** Each letter tells the whole anew. What was in the field before they wrote something else there stays theirs. */
  into({ field, value, isSecret, names }: Pick<Told, "field" | "value" | "isSecret" | "names">): void {
    const before = this.all.get(field);
    const said = [...(before?.said ?? [])];
    const last = said.at(-1) ?? "";
    let same = 0;
    while (same < last.length && last[same] === value[same]) same++;
    if (same * 2 >= Math.max(last.length, value.length)) said.splice(-1, 1, value);
    else if (!last.startsWith(value)) said.push(value);
    const isCode = soundsPrivate(names) || (/^\s*\d{3,8}\s*$/.test(value) && soundsLikeCode(names));
    this.all.set(field, { said: said.slice(-50), isSecret: isSecret || isCode || before?.isSecret === true });
  }

  /** `isSecret`: only their passwords, cards and codes, or only the rest. */
  said(isSecret?: boolean): string[] {
    return [...this.all.values()].filter((each) => isSecret === undefined || each.isSecret === isSecret).flatMap(({ said }) => said);
  }

  get fields(): string[] {
    return [...this.all.keys()];
  }
}

/** When they last did something in a tab, and when they last pressed something there. */
interface Last {
  at: number;
  pressed: number;
}

/** The tabs the person opened. */
export class OwnTabs {
  private readonly tabs = new Map<string, Last>();
  readonly typed = new Typed();

  constructor(private readonly chrome: Chrome) {
    chrome.on((event) => this.heard(event));
  }

  /** One that no tab of the bot's opened. What a page there opens is only as much the person's as that page was. */
  opens({ target, session, opener }: NewTab): void {
    this.tabs.set(target, opener === "" ? { at: Date.now(), pressed: Date.now() } : { ...this.last(opener) });
    for (const what of [watches, seesAll]) void what(this.chrome, session).catch(() => undefined);
  }

  /** A window of another site in one of them. */
  meets(tab: string, session: string): void {
    if (this.has(tab)) void watches(this.chrome, session).catch(() => undefined);
  }

  has = (tab: string): boolean => this.tabs.has(tab);
  last = (tab: string): Last => this.tabs.get(tab) ?? { at: 0, pressed: 0 };

  /**
   * They wrote this address in the window themself. Chrome shows an address before its page is there only then, and for the
   * one that's there already nobody can tell. `at`: where the tab is.
   */
  async goesTo({ tab, request, before }: Paused, at: string): Promise<void> {
    if (before) return;
    const { targetInfo } = (await this.chrome.send("Target.getTargetInfo", { targetId: tab }).catch(() => ({ targetInfo: { url: "" } }))) as { targetInfo: { url: string } };
    const [shown, next, now] = [targetInfo.url, request.url, at].map((url) => url.split("#")[0]);
    if (shown === next && next !== now) this.tabs.set(tab, { at: Date.now(), pressed: Date.now() });
  }

  private heard({ method, params, sessionId = "" }: CdpEvent): void {
    if (method !== "Runtime.bindingCalled" || params.name !== TELL) return;
    const tab = this.chrome.tabOf(sessionId);
    if (!this.has(tab)) return;
    const told = JSON.parse(String(params.payload)) as Told;
    const { here, presses, field } = told;
    const last = this.last(tab);
    if (here === "pointerdown" || here === "keydown") this.tabs.set(tab, { at: Date.now(), pressed: presses ? Date.now() : last.pressed });
    else if (field && last.at > 0) this.typed.into(told);
  }
}
