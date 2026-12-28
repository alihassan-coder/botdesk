import type { BotLessons, ID, KeptLesson, Lesson, LessonAnswer, LessonPeriod, LessonRoom } from "@/data/types";

/** The words for what people taught a bot (ADR 0062). Pure. `who`: "You", or a teammate's name. */

/** What the person did, which the bot now asks about. */
export function whatHappened({ signal, about }: Pick<Lesson, "signal" | "about">, who: string): string {
  switch (signal) {
    case "edited":
      return `${who} changed “${about}” before approving it.`;
    case "denied":
      return `${who} said no to “${about}”.`;
    case "undone":
      return `${who} undid “${about}”.`;
    case "told":
      return `${who} asked for this.`;
  }
}

/** For whom it was taught, after who and when: "Sara taught it on Nov 12, for everyone". */
export const forWhom = ({ forEveryone }: Pick<Lesson, "forEveryone">) => (forEveryone ? "for everyone" : "for your own chats");

/** What an answer did, and what happened since: the line under the sentence once nobody is asked any more. */
export function lessonOutcome(lesson: Lesson, botName: string, people: { taughtBy: string; changedBy: string }): string {
  if (!lesson.text) return `${people.taughtBy} keeps what ${botName} learned from this for their own chats.`;
  switch (lesson.status) {
    case "suggested":
      return `${botName} asked ${people.taughtBy} whether to always do it like this.`;
    case "kept":
      return `Remembered. ${botName} works this way from its next task on, ${lesson.forEveryone ? "in everyone's chats" : "in your own chats"}.`;
    case "declined":
      return `Just this once. ${botName} won't bring this up again.`;
    case "removed":
      return `${people.changedBy} removed this. ${botName} doesn't work by it any more.`;
    case "replaced":
      return "Another lesson took its place.";
  }
}

/** The kept ones a yes takes away. */
export const takesPlaceOf = ({ replaces }: Pick<Lesson, "replaces">, forEveryone: boolean): KeptLesson[] => (forEveryone ? replaces.everyone : replaces.own);

/** Your own never takes away everyone's: that one stays, and in your chats yours counts. */
export const staysBeside = ({ replaces }: Pick<Lesson, "replaces">, forEveryone: boolean): KeptLesson[] =>
  forEveryone ? [] : replaces.everyone.filter((each) => each.forEveryone);

/** A yes to exactly what you read: the sentence, for whom, and the ones it takes the place of. `keepBoth`: of none, they say different things. */
export function yesTo(lesson: Lesson, { text = lesson.text, forEveryone = lesson.forEveryone, keepBoth = false } = {}): Extract<LessonAnswer, { answer: "remember" }> {
  const rivals = takesPlaceOf(lesson, forEveryone).map(({ id, text }) => ({ id, text }));
  if (keepBoth && rivals.length > 0) return { answer: "remember", text, forEveryone, replaces: [], keepBoth };
  return { answer: "remember", text, forEveryone, replaces: rivals };
}

const quoted = (lessons: KeptLesson[]) => lessons.map(({ text }) => `“${text}”`).join(" and ");

/** Said before one is put back that another took the place of. A lesson that ends in a full stop ends the sentence. */
export const whatPuttingBackDoes = (lesson: Lesson) =>
  `This brings back “${lesson.text}” and removes ${quoted(takesPlaceOf(lesson, lesson.forEveryone))}.`.replace(/([.!?]”)\.$/, "$1");

const often = ({ corrected, actions }: LessonPeriod) => `${corrected} of ${actions}`;

/** "Corrected 6 of 20 actions in its first month, 1 of 18 in the last 30 days." Nothing before there's enough to count. */
export function correctionsLine({ before, now }: Pick<BotLessons, "before" | "now">): string | undefined {
  if (before && now) return `Corrected ${often(before)} actions in its first month, ${often(now)} in the last 30 days.`;
  if (now) return `Corrected ${often(now)} actions in the last 30 days.`;
  if (before) return `Corrected ${often(before)} actions in its first month. Too few since then to compare.`;
  return undefined;
}

/** Said once a bot is close to full: before that, how much it holds is nobody's concern. */
export const roomLines = ({ everyone, own }: BotLessons["room"]): string[] =>
  [roomLine(everyone, "for everyone"), roomLine(own, "for your own chats")].filter((line) => line !== undefined);

function roomLine({ lessons, mostLessons, characters, mostCharacters }: LessonRoom, whose: string): string | undefined {
  if (lessons < mostLessons * 0.8 && characters < mostCharacters * 0.8) return undefined;
  if (lessons >= mostLessons || characters >= mostCharacters) return `No room for more lessons ${whose}. Remove one of those before you teach it another.`;
  return `Nearly full: ${lessons} of ${mostLessons} lessons ${whose}. Short ones leave more room.`;
}

/** How a person is named here: you, a teammate, or somebody who left. */
export const personName = (id: ID | undefined, me: ID, name: string | undefined) => (id === me ? "You" : (name ?? "Someone who left"));
