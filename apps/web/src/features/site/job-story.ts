import type { Mood } from "@botdesk/characters";
import type { ReceiptPart, ReceiptRow, ReceiptState } from "@/data/types";

/*
 * The hero's sample job, from the question to the receipt. Pure: what has happened by each step, and
 * how the two bots look. The page opens on the finished job; "Play it from the start" runs the steps.
 * The people, the company and the numbers are made up, and the page says so.
 */

export const STEP = { asked: 0, reading: 1, found: 2, writing: 3, asking: 4, decided: 5, answered: 6, checked: 7 } as const;
export type Step = (typeof STEP)[keyof typeof STEP];
export const LAST_STEP = STEP.checked;

export type Decision = "approved" | "denied" | null;

/** How long each step stays before the next one, in ms. `asking` waits for the visitor instead. */
export const STAY: Partial<Record<Step, number>> = {
  [STEP.asked]: 900,
  [STEP.reading]: 1500,
  [STEP.found]: 3200,
  [STEP.writing]: 1300,
  [STEP.decided]: 900,
  [STEP.answered]: 1400,
};

/** The step after this one, or null when the story waits for the visitor or is over. */
export function nextStep(step: Step, decision: Decision): Step | null {
  if (step === STEP.asking || step === LAST_STEP) return null;
  // Nothing was sent, so there's nothing to look up.
  if (step === STEP.answered && decision === "denied") return null;
  return (step + 1) as Step;
}

/** The story is over: the button says "Play it from the start" again. */
export const isOver = (step: Step, decision: Decision) => step === LAST_STEP || (step === STEP.answered && decision === "denied");

export function moodsAt(step: Step, decision: Decision): { expenses: Mood; inbox: Mood } {
  return {
    expenses: step === STEP.asked ? "ready" : step === STEP.reading ? "working" : step === STEP.found ? "done" : "ready",
    inbox:
      step < STEP.writing ? "ready"
      : step === STEP.writing ? "working"
      : step === STEP.asking ? "approval"
      : decision === "denied" ? "ready"
      : step === STEP.checked ? "done"
      : "working",
  };
}

/** What a screen reader hears while the story plays. */
export const HEARD: Record<Step, string> = {
  [STEP.asked]: "You ask about the Globex invoice.",
  [STEP.reading]: "Expense Manager is working.",
  [STEP.found]: "Expense Manager found $80 too much, and hands over to Inbox Manager.",
  [STEP.writing]: "Inbox Manager is writing an email.",
  [STEP.asking]: "Inbox Manager wants to send an email to Vicky. Approve or deny it.",
  [STEP.decided]: "",
  [STEP.answered]: "Inbox Manager answered.",
  [STEP.checked]: "The receipt is there.",
};

export const EMAIL = {
  title: "Send an email to Vicky (Globex)",
  summary: "Asks her to correct the invoice to 10 seats.",
  body: "Hi Vicky, invoice 1042 bills us for 12 seats. We agreed on 10. Could you send a corrected one?",
};

const CHECKER = { name: "GPT", model: "GPT", company: "OpenAI", sameCompany: false };

/** One line of a receipt, with the parts these don't use left empty. */
const row = (state: ReceiptState, title: string, detail: string): ReceiptRow => ({
  state,
  title,
  detail,
  link: null,
  by: state === "confirmed" ? "botdesk" : "checker",
  count: 1,
  ask: null,
});

const receipt = (...rows: ReceiptRow[]): ReceiptPart => ({ type: "receipt", checker: CHECKER, note: null, disagreement: false, rows });

export const EXPENSES_RECEIPT = receipt(
  row("fixed", "$80 too much", "GPT found that the first answer said $60. Expense Manager changed its answer, and GPT doesn't find it any more."),
);

export const INBOX_RECEIPT = receipt(
  row("not_confirmed", "“You'll have 30 days to pay”", "GPT found that neither the invoice nor the agreement says so."),
  row("confirmed", "Email to vicky@globex.example", "BotDesk found it in Gmail's Sent folder."),
);
