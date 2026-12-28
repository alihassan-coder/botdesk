import type { BotLessons, ID, KeptLesson, Lesson, LessonAnswer, LessonRoom } from "../types";
import { ago } from "./fixtures";

/**
 * MOCK: what the demo's Sales Outbound was taught (ADR 0062). Ali changed an email before it went out, and is
 * asked about it in their chat; it already works by a few sentences, and one of them didn't stick. Only
 * src/data/store.ts imports this.
 */

const DAYS = 60 * 24;

const NOTHING: Lesson["replaces"] = { everyone: [], own: [] };

const lesson = (patch: Pick<Lesson, "id" | "text" | "createdAt"> & Partial<Lesson>): Lesson => ({
  botId: "b_sales", status: "kept", signal: "edited", about: "Send an email", forEveryone: true, taughtBy: "u_me",
  answeredAt: patch.createdAt, didntStick: false, canAnswer: false, canChange: true, canTeachEveryone: true, replaces: NOTHING, ...patch,
});

/** Which kept lesson each one was suggested against: together they are one line, of which only one is kept, unless you said "Keep both". */
const AGAINST: Record<ID, ID> = { l_discount: "l_yearly" };
type DemoLesson = Lesson & { hasNoRival?: true };
const lineOf = (all: DemoLesson[], id: ID): ID[] =>
  AGAINST[id] && !all.find((each) => each.id === id)?.hasNoRival ? [id, ...lineOf(all, AGAINST[id])] : [id];

/** What a yes to it takes the place of, as the API says it. */
function replaces(all: Lesson[], { id, status }: Lesson): Lesson["replaces"] {
  if (status === "kept") return NOTHING;
  const line = lineOf(all, id);
  const kept = all.filter((each) => each.status === "kept" && lineOf(all, each.id).at(-1) === line.at(-1));
  const shown = (some: Lesson[]): KeptLesson[] => some.map(({ id, text, forEveryone }) => ({ id, text, forEveryone }));
  return { everyone: shown(kept.filter((each) => each.forEveryone || line.includes(each.id))), own: shown(kept.filter((each) => !each.forEveryone)) };
}

const asOneSet = (all: Lesson[]): Lesson[] => all.map((each) => ({ ...each, replaces: replaces(all, each) }));

const yearly = lesson({ id: "l_yearly", text: "Offer up to 15% off when they pay for the year.", forEveryone: false, createdAt: ago(16 * DAYS) });

export const lessons: Lesson[] = asOneSet([
  lesson({ id: "l_opener", text: "Open with something the person did this month, never with “I hope this finds you well”.", taughtBy: "u_sara", createdAt: ago(38 * DAYS) }),
  lesson({ id: "l_short", text: "Keep a first email under 90 words.", signal: "denied", createdAt: ago(31 * DAYS), didntStick: true }),
  yearly,
  lesson({ id: "l_monday", text: "Send nothing on a Monday morning.", signal: "undone", createdAt: ago(24 * DAYS), status: "removed", changedBy: "u_me", changedAt: ago(4 * DAYS) }),
  lesson({
    id: "l_discount", text: "Offer at most 10% off, also when they pay for the year.", forEveryone: false, createdAt: ago(117),
    status: "suggested", answeredAt: undefined, canAnswer: true,
  }),
]);

const periods: Record<ID, Pick<BotLessons, "before" | "now">> = {
  b_sales: { before: { actions: 20, corrected: 6 }, now: { actions: 18, corrected: 1 } },
  b_inbox: { now: { actions: 44, corrected: 6 } },
};

const room = (kept: Lesson[], mostLessons: number, mostCharacters: number): LessonRoom => ({
  lessons: kept.length, mostLessons, characters: kept.reduce((sum, each) => sum + each.text.length, 0), mostCharacters,
});

/** A bot's page, as the API would put it together. */
export function page(all: Lesson[], botId: ID): BotLessons {
  const its = all.filter((each) => each.botId === botId);
  const kept = its.filter((each) => each.status === "kept").toSorted((a, b) => Number(b.forEveryone) - Number(a.forEveryone));
  return {
    kept,
    gone: its.filter((each) => each.status === "removed" || each.status === "replaced"),
    room: { everyone: room(kept.filter((each) => each.forEveryone), 12, 1200), own: room(kept.filter((each) => !each.forEveryone), 8, 800) },
    ...periods[botId],
  };
}

const change = (all: Lesson[], id: ID, patch: Partial<DemoLesson>) => asOneSet(all.map((each) => (each.id === id ? { ...each, ...patch } : each)));

export const removed = (all: Lesson[], id: ID, me: ID, now: string): Lesson[] => change(all, id, { status: "removed", changedBy: me, changedAt: now });

export const reworded = (all: Lesson[], id: ID, text: string, me: ID, now: string): Lesson[] =>
  change(all, id, { text, changedBy: me, changedAt: now, didntStick: false });

/** A yes or a no, and what makes way for it. */
export function answered(all: Lesson[], id: ID, answer: LessonAnswer, me: ID, now: string): Lesson[] {
  if (answer.answer === "just-once") return change(all, id, { status: "declined", answeredAt: now });
  const { text, forEveryone, replaces: makesWay, keepBoth, drop = [] } = answer;
  const without = makesWay.reduce((left, each) => change(left, each.id, { status: "replaced", changedBy: me, changedAt: now }), all);
  const kept = change(without, id, { status: "kept", text, forEveryone, answeredAt: now, changedBy: undefined, changedAt: undefined, didntStick: false, canAnswer: false, ...(keepBoth ? { hasNoRival: true as const } : {}) });
  return drop.reduce((left, each) => removed(left, each, me, now), kept);
}
