import type { ActionKind, BotTrust, Person, Promotion, PromotionAnswer } from "../types";
import { ago, draftsQuestion } from "./fixtures";

/**
 * MOCK: the demo bots' records (ADR 0041). Inbox Manager has worked for a few weeks: it labels by
 * itself, asks about drafts, is getting there with the team's drafts, and always asks before it archives, or before it sends, because it
 * reads the email first.
 */
type Standing = Pick<BotTrust, "question" | "kinds">;
/** Where a demo bot starts: decisions made in the demo add to these. */
type Start = Standing & Pick<BotTrust, "counts" | "latest">;

const GMAIL = "ali@acme.dev";
const ALI: Person = { id: "u_me", name: "Ali Hassan" };

const kind = (patch: Pick<ActionKind, "state" | "title"> & Partial<ActionKind>): ActionKind => ({
  key: patch.title, accountLabel: GMAIL, canRemove: false, stillAsksWhenTainted: false,
  approvedInARow: 0, approvalsNeeded: 0, days: 0, daysNeeded: 0, ...patch,
});

export const NEW: Start = { kinds: [], counts: { approved: 0, edited: 0, denied: 0, expired: 0 }, latest: [] };

export const trust: Record<string, Start> = {
  b_inbox: {
    question: draftsQuestion,
    kinds: [
      kind({ state: "by-itself", title: "Add email labels", since: ago(60 * 24 * 9), ruleId: "rule_labels", savedBy: ALI, canRemove: true }),
      kind({ state: "on-its-way", key: "drafts-team", title: "Draft an email", accountLabel: "team@acme.dev", approvedInARow: 3, approvalsNeeded: 5, days: 2, daysNeeded: 2 }),
      kind({ state: "always-asks", title: "Archive an email thread", why: "not-earned" }),
      kind({ state: "always-asks", title: "Send an email", why: "outside", stillAsksWhenTainted: true }),
    ],
    counts: { approved: 38, edited: 4, denied: 2, expired: 0 },
    latest: [
      { approvalId: "a_old_1", threadId: "t_inbox", title: "Send an email", summary: "Sends Globex the pricing sheet.", status: "denied", note: "last year's pricing sheet", by: ALI, decidedAt: ago(60 * 26) },
      { approvalId: "a_old_2", threadId: "t_inbox", title: "Archive an email thread", summary: "Three newsletters from this week.", status: "approved", by: ALI, decidedAt: ago(60 * 28) },
    ],
  },
  // Its emails get corrected now and then (ADR 0062: `lessons-demo.ts` counts the same ones), so it still asks.
  b_sales: {
    kinds: [kind({ state: "on-its-way", title: "Send an email", approvalsNeeded: 5, daysNeeded: 2 })],
    counts: { approved: 31, edited: 4, denied: 1, expired: 0 },
    latest: [],
  },
};

const ORDER: ActionKind["state"][] = ["by-itself", "asks-again", "on-its-way", "always-asks"];

/** What an answer does to the record, as the API would (`trust_service.answer`). */
export function afterAnswer(record: Standing, promotionId: string, answer: PromotionAnswer, me: Person, now: string): { record: Standing; promotion?: Promotion } {
  const { question, kinds } = record;
  const asked = question?.id === promotionId ? question : kinds.find((k) => k.promotion?.id === promotionId)?.promotion;
  if (!asked) return { record };
  const promotion: Promotion = { ...asked, status: answer === "yes" ? "accepted" : answer, settledBy: me, settledAt: now };
  const about = { title: asked.title, commandPrefix: asked.commandPrefix, accountLabel: asked.accountLabel, stillAsksWhenTainted: asked.stillAsksWhenTainted };
  const answered =
    answer === "yes" ? kind({ ...about, state: "by-itself", since: now, ruleId: `rule_${promotionId}`, savedBy: me, canRemove: true })
    : answer === "never" ? kind({ ...about, state: "always-asks", why: "never", promotion })
    : kind({ ...about, state: "on-its-way", approvalsNeeded: asked.asksAgainAfter, daysNeeded: 2 });
  const others = kinds.filter((k) => !(k.title === asked.title && k.commandPrefix === asked.commandPrefix && k.accountLabel === asked.accountLabel));
  return {
    promotion,
    record: {
      question: question?.id === promotionId ? undefined : question,
      kinds: [...others, answered].sort((a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state)),
    },
  };
}

/** "Ask me again": the rule goes, and can be given back. */
export function afterAskAgain(record: Standing, botId: string, ruleId: string, me: Person, now: string): Standing {
  return {
    ...record,
    kinds: record.kinds.map((k) =>
      k.ruleId !== ruleId
        ? k
        : kind({
            title: k.title, key: k.key, commandPrefix: k.commandPrefix, accountLabel: k.accountLabel, state: "asks-again",
            promotion: {
              id: `back_${ruleId}`, botId, status: "lost", title: k.title, accountLabel: k.accountLabel, approvals: 0, approvedByYou: false,
              asksAgainAfter: 5, stillAsksWhenTainted: k.stillAsksWhenTainted, reason: "asked", settledBy: me, settledAt: now, canAnswer: true,
            },
          }),
    ),
  };
}
