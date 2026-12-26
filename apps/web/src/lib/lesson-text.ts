import type { BotLessons, ID, Lesson, LessonPeriod } from "@/data/types";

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
      return "A newer lesson took its place.";
  }
}

/** The kept one it says the opposite of. Your own never takes away everyone's: in your chats, yours counts. */
export function whatItReplaces(replaces: NonNullable<Lesson["replaces"]>, forEveryone: boolean): { before: string; after: string } {
  if (replaces.forEveryone && !forEveryone) return { before: "Everyone taught it:", after: "In your own chats, yours counts instead." };
  return { before: "It takes the place of:", after: "" };
}

const often = ({ corrected, actions }: LessonPeriod) => `${corrected} of ${actions}`;

/** "Corrected 6 of 20 actions in its first month, 1 of 18 in the last 30 days." Nothing before there's enough to count. */
export function correctionsLine({ before, now }: Pick<BotLessons, "before" | "now">): string | undefined {
  if (before && now) return `Corrected ${often(before)} actions in its first month, ${often(now)} in the last 30 days.`;
  if (now) return `Corrected ${often(now)} actions in the last 30 days.`;
  if (before) return `Corrected ${often(before)} actions in its first month. Too few since then to compare.`;
  return undefined;
}

/** Said once a bot is close to full: before that, how much it holds is nobody's concern. */
export function roomLine({ lessons, mostLessons, characters, mostCharacters }: BotLessons["room"]): string | undefined {
  if (lessons < mostLessons * 0.8 && characters < mostCharacters * 0.8) return undefined;
  if (lessons >= mostLessons || characters >= mostCharacters) return "It's full. Remove one before you teach it another.";
  return `Nearly full: ${lessons} of ${mostLessons} lessons. Short ones leave more room.`;
}

/** How a person is named here: you, a teammate, or somebody who left. */
export const personName = (id: ID | undefined, me: ID, name: string | undefined) => (id === me ? "You" : (name ?? "Someone who left"));
