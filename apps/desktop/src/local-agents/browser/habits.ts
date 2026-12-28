/*
 * What pages send all the time by themselves, by how it looks (ADR 0064). That's a guess, so it lets nothing go: it only
 * tells what a press didn't bring about, so that nobody is asked about it. Pure.
 */
import { differ, isMark, isTick, type Look } from "./sending";

const MAX = 1_000;

interface Seen {
  last: Look;
  /** How often in one page. */
  document: string;
  often: number;
  isRegular: boolean;
  /** Where it was another each time. */
  moving: Set<number>;
}

export class Habits {
  private readonly seen = new Map<string, Seen>();

  /** A page sent this, or wanted to, before the bot did anything on it. */
  saw(look: Look, document: string): void {
    const before = this.seen.get(look.kind);
    if (!before && this.seen.size >= MAX) return;
    const often = before?.document === document ? before.often + 1 : 1;
    const moving = new Set([...(before?.moving ?? []), ...(before ? differ(before.last, look)! : [])]);
    this.seen.set(look.kind, { last: look, document, often, isRegular: before?.isRegular === true || often > 1, moving });
  }

  /** Whether it's one of those again: only numbers, times and codes are others now that were others each time. */
  has(look: Look): boolean {
    const its = this.seen.get(look.kind);
    return its?.isRegular === true && differ(its.last, look)!.every((at) => its.moving.has(at) && isMark(its.last.values[at]) && isMark(look.values[at]));
  }
}

/** Whether a page goes on with what someone was just asked about: nothing but numbers and times are others. */
export const goesOnWith = (asked: Look, look: Look): boolean => differ(asked, look)?.every((at) => isTick(asked.values[at]) && isTick(look.values[at])) ?? false;
