import type { ID, Message, Offer } from "../types";

/**
 * MOCK: Ali asked the Expense Manager for the same thing three evenings in a row, so it offers to do it by itself
 * (ADR 0065). Only src/data/store.ts imports this, and fixtures.ts, which passes its clock (`ago`).
 */

type Ago = (minutes: number) => string;

const DAYS = 60 * 24;
const WORDS = "Sum up today's expenses and flag anything over $500.";
/** Monday, Tuesday and Wednesday, a little after ten in the evening. */
const ASKED = [402 + 2 * DAYS, 408 + DAYS, 402];

export const offers = (ago: Ago): Offer[] => [
  {
    id: "o_expenses", botId: "b_expense", status: "open", name: "Sum up today's expenses and flag anything over $500", words: WORDS,
    askedAt: ASKED.map(ago), cron: "0 22 * * 1-5", timezone: "Europe/London", createdAt: ago(399),
    securityLevel: "ask-before-acting", withoutAsking: [], teammates: [], otherTeammates: false,
  },
];

const CHAT = { threadId: "t_expense" };
const asked = (id: ID, createdAt: string): Message => ({ id, ...CHAT, author: { type: "user", id: "u_me" }, createdAt, parts: [{ type: "text", text: WORDS }] });
const replied = (id: ID, createdAt: string, text: string): Message => ({ id, ...CHAT, author: { type: "bot", id: "b_expense" }, createdAt, parts: [{ type: "text", text }] });

/** The evenings before the last one. */
export const evenings = (ago: Ago): Message[] => [
  asked("m44", ago(ASKED[0])),
  replied("m45", ago(ASKED[0] - 2), "4 receipts, $212.40 in all. Nothing over $500."),
  asked("m46", ago(ASKED[1])),
  replied("m47", ago(ASKED[1] - 2), "6 receipts, $1,094.60 in all. One is over $500: the $640 flight to Berlin, booked by Sara."),
];
export const lastAsked = (ago: Ago): Message => asked("m49b", ago(ASKED[2]));
/** The card, after the answer to it. */
export const card = (ago: Ago): Message => ({
  id: "m51", ...CHAT, author: { type: "system", id: "system" }, createdAt: ago(399),
  parts: [{ type: "text", text: "Should I do this by myself from now on? Sum up today's expenses and flag anything over $500" }, { type: "offer", offerId: "o_expenses" }],
});

export const answered = (all: Offer[], id: ID, now: string, routineId?: ID): Offer[] =>
  all.map((each) => (each.id === id ? { ...each, status: routineId ? "accepted" : "declined", answeredAt: now, ...(routineId ? { routineId } : {}) } : each));
