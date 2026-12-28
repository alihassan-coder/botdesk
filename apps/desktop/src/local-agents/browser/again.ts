/*
 * What the person is asked over the bot's window when their own press brings up something they said no to (ADR 0064). It's
 * the app that asks, not the page: what the website wrote stands below, marked as that, and can't look like ours.
 */
import type { Again } from "./holds";

/** The buttons, and which of them is chosen by itself and with Escape. */
export const ANSWERS = { buttons: ["Send it", "Don't send"], yes: 0, no: 1 } as const;

const MAX_LINES = 8;
const plain = (text: string, most: number): string => {
  const words = text.replace(/[\p{C}\p{Z}\s]+/gu, " ").trim();
  return words.length > most ? `${words.slice(0, most).trimEnd()}…` : words;
};

export function questionOf({ before, what, sending: { fields, unread } }: Again): { message: string; detail: string } {
  const it = plain(what, 200);
  const message = {
    this: `You said no to this before: ${it}. Send it now?`,
    alike: `You said no to something like this before. Send this now: ${it}?`,
    open: `Nobody had answered yet about this: ${it}. Send it now?`,
  }[before];
  const lines = fields.slice(0, MAX_LINES).map(({ label, value, covered }) => `${plain(label, 60)}: ${covered ? "(not shown)" : plain(value, 100)}`);
  if (fields.length > MAX_LINES) lines.push(`and ${fields.length - MAX_LINES} more`);
  if (unread) lines.push(unread);
  return { message, detail: lines.length > 0 ? `What the website would send:\n${lines.map((line) => `  ${line}`).join("\n")}` : "" };
}
