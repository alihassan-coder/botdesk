import type { Message, ReplyErrorCode } from "@/data/types";

/**
 * What to say when a reply didn't finish, and the ways on, the best one first. The API's own sentence says why;
 * these say what it means for the person. Pure, so every case is easy to test.
 */

/** A button on the notice. "change-model" also answers again, with the model picked. */
export type WayOn = "try-again" | "change-model" | "add-key" | "check-key" | "local-agents";

export interface ReplyProblem {
  title: string;
  ways: WayOn[];
}

/** Budgets, limits and Stop have notices of their own; these are the rest. */
const KNOWN: Record<Exclude<ReplyErrorCode, "budget" | "limit" | "stopped">, (bot: string) => ReplyProblem> = {
  no_model: (bot) => ({ title: `${bot} has no AI model to work with yet`, ways: ["add-key", "change-model", "try-again"] }),
  provider_key_invalid: () => ({ title: "The AI provider refused the key", ways: ["check-key", "try-again"] }),
  provider_no_credit: () => ({ title: "The AI account is out of credit", ways: ["change-model", "try-again"] }),
  provider_rate_limited: () => ({ title: "The AI provider is busy", ways: ["try-again", "change-model"] }),
  model_unavailable: (bot) => ({ title: `${bot}'s model isn't available`, ways: ["change-model", "try-again"] }),
  context_too_long: (bot) => ({ title: `This is more than ${bot}'s model can read at once`, ways: ["change-model", "try-again"] }),
  local_agent_unavailable: () => ({ title: "No computer picked this up", ways: ["local-agents", "change-model", "try-again"] }),
};

/** Any other failure: we don't know what would fix it, so trying again is the honest offer. */
export function replyProblem(message: Pick<Message, "errorCode">, botName = "The bot"): ReplyProblem {
  const code = message.errorCode;
  const known = code && code in KNOWN ? KNOWN[code as keyof typeof KNOWN] : undefined;
  return known ? known(botName) : { title: `${botName} couldn't finish this reply`, ways: ["try-again"] };
}

/**
 * How far the chat has moved on: a failed reply before this position needs nothing from anyone any more, since
 * something was asked after it, or its bot answered since. Its notice becomes a quiet line.
 */
export function hasMovedOn(messages: Message[], index: number): boolean {
  const { author } = messages[index];
  return messages.slice(index + 1).some((m) => m.author.type === "user" || (m.author.type === author.type && m.author.id === author.id));
}
