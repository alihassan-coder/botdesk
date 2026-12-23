import type { Mood } from "@botdesk/characters";

/*
 * How a bot earns a small job (ADR 0041), for the visitor to play: approve drafts until Inbox
 * Manager asks to do them alone, and see one change take it back. Pure.
 */

/** Yeses in a row before the bot asks. The app wants them on two different days too, and the page says so. */
export const GOAL = 5;

/** asking: a draft waits for your yes. question: may it do these alone? alone: it does. never: you said it always asks. */
export type TrustStage = "asking" | "question" | "alone" | "never";

export interface TrustState {
  stage: TrustStage;
  /** Yeses in a row. */
  row: number;
  /** Which draft is on the desk. */
  draft: number;
  /** What just happened, in BotDesk's words. */
  note: string;
}

export type TrustAction = "approve" | "change" | "yes" | "not-yet" | "never" | "start-again";

export const TRUST_START: TrustState = { stage: "asking", row: 3, draft: 0, note: "" };

export const DRAFTS = [
  { to: "Mia", text: "Thanks, Mia. Tuesday at 10 works for all of us." },
  { to: "Jonas", text: "Hi Jonas, the signed form is attached. Anything else you need?" },
  { to: "Priya", text: "Hi Priya, we can't make Friday. Would Monday work?" },
  { to: "Leo", text: "Hi Leo, thanks for the photos. The second one is perfect." },
];

export function trustReducer(state: TrustState, action: TrustAction): TrustState {
  const next = { ...state, draft: state.draft + 1, note: "" };
  switch (action) {
    case "approve": {
      const row = Math.min(state.row + 1, GOAL);
      return { ...next, row, stage: row === GOAL && state.stage === "asking" ? "question" : state.stage };
    }
    case "change":
      return state.stage === "alone"
        ? { ...next, stage: "asking", row: 0, note: "You changed one, so it asks again." }
        : { ...next, row: 0, note: "You changed one, so the count starts again." };
    case "yes":
      return { ...state, stage: "alone", note: "" };
    case "not-yet":
      return { ...state, stage: "asking", row: 0, note: "It keeps asking, and brings this up again after 5 more in a row." };
    case "never":
      return { ...state, stage: "never", note: "It always asks before this one." };
    case "start-again":
      return TRUST_START;
  }
}

export const trustMood = (stage: TrustStage): Mood => (stage === "alone" ? "done" : stage === "never" ? "ready" : "approval");
