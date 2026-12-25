import type { AlwaysAsks, ApprovalRecord, BotTrust, Person, Promotion } from "@/data/types";

/**
 * The words for a bot's record (ADR 0041). Pure. A question, and losing trust, are in the bot's own
 * words; what an answer did, and the record itself, are BotDesk's.
 */

/** One kind of action: the whole tool on one account, or the commands that start the same way. */
type Kind = Pick<Promotion, "title" | "commandPrefix" | "accountLabel">;

/** "Draft an email" → "draft an email"; "PDF export" stays as it is. */
const lowerFirst = (text: string) => (/^[A-Z][A-Z]/.test(text) ? text : text.charAt(0).toLowerCase() + text.slice(1));

/** A kind of action as something to do: "draft an email on ali@acme.dev". */
function toDo({ title, commandPrefix, accountLabel }: Kind): string {
  const what = commandPrefix ? `run commands starting with “${commandPrefix}”` : lowerFirst(title);
  return accountLabel ? `${what} on ${accountLabel}` : what;
}

const isMe = (person: Person | undefined, meId: string) => person?.id === meId;

/** The quiet line on a waiting card, or null when the record has nothing worth saying. */
export function recordLine({ approvedInARow, approvedByYou, last }: ApprovalRecord, meId: string): string | null {
  if (last?.status === "denied") {
    const said = isMe(last.by, meId) ? "You denied this last time" : last.by ? `${last.by.name} denied this last time` : "This was denied last time";
    return last.note ? `${said}: ${last.note}` : said;
  }
  if (last?.status === "edited") {
    return isMe(last.by, meId) ? "You changed the last one before approving it"
      : last.by ? `${last.by.name} changed the last one before approving it`
      : "The last one was changed before it was approved";
  }
  if (approvedInARow < 2) return null;
  return approvedByYou ? `You've approved ${approvedInARow} of these in a row` : `The last ${approvedInARow} of these were approved without a change`;
}

/** What the bot asks, in its own words. */
export function promotionQuestion(promotion: Promotion): string {
  const { approvals, approvedByYou } = promotion;
  const record = approvedByYou ? `You've approved my last ${approvals} without changing one.` : `My last ${approvals} were approved without a change.`;
  // Where a yes reaches further than people would guess, the question itself says it.
  const alsoThen = promotion.stillAsksWhenTainted ? "" : ", also after I've read an email or a web page";
  return `${record} May I ${toDo(promotion)} without asking${alsoThen}?`;
}

/** What an answer did: the one sentence that takes the question's place. */
export function promotionOutcome(promotion: Promotion, botName: string): string | null {
  switch (promotion.status) {
    case "accepted":
      return `${botName} can ${toDo(promotion)} without asking now. One correction from you takes this back.`;
    case "not-yet":
      return `${botName} keeps asking, and brings this up again after ${promotion.asksAgainAfter} more in a row.`;
    case "never":
      return `${botName} always asks before this. You can change that in its details.`;
    default:
      return null;
  }
}

/** Why it was taken back: "you denied this one" on the card it was about, "you denied one" elsewhere. */
export function lostBecause({ reason, settledBy }: Promotion, meId: string, { here, self }: { here: boolean; self: string }): string {
  const who = isMe(settledBy, meId) ? "you" : (settledBy?.name ?? "someone");
  const one = here ? "this one" : "one";
  switch (reason) {
    case "denied":
      return `${who} denied ${one}`;
    case "edited":
      return `${who} changed ${one}`;
    case "undone":
      return `${who} undid ${one}`;
    case "asked":
      return `${who} asked ${self} to`;
    default:
      return "a check found one that was wrong";
  }
}

/** Limits that hold whatever the bot's record is; the others say why one kind of action asks. */
type Limit = Exclude<AlwaysAsks, "never" | "not-earned">;

const LIMIT: Record<Limit, string> = {
  spend: "spending money",
  destructive: "deleting for good",
  credential: "sign-ins and access",
  "acts-for-you": "changing your bots",
  websites: "clicking and typing on websites",
  "own-api": "changing an app connected by its API",
  outside: "sending after it has read outside text",
};

const isLimit = (why: AlwaysAsks): why is Limit => why in LIMIT;

/** What always asks at this level, as one phrase: "Spending money, deleting for good, …". */
export function limitsLine(limits: AlwaysAsks[]): string {
  const said = new Intl.ListFormat("en-US").format(limits.flatMap((limit) => (isLimit(limit) ? [LIMIT[limit]] : [])));
  return said.charAt(0).toUpperCase() + said.slice(1);
}

/** Why one kind of action always asks. */
export function whyItAsks(why: AlwaysAsks | undefined, promotion: Promotion | undefined, meId: string): string {
  if (why === "never") return isMe(promotion?.settledBy, meId) ? "You said never" : `${promotion?.settledBy?.name ?? "Someone"} said never`;
  if (why === "outside") return "It has read outside text first each time, like an email or a web page";
  if (why === "not-earned") return "It can't earn this. You can choose Always allow when it asks";
  return why ? limitsLine([why]) : "";
}

/** The record in one sentence, first on the bot's page. */
export function trustHeadline({ level, kinds, counts }: BotTrust): string {
  if (level === "read-only") return "Read-only: it changes and sends nothing.";
  if (level === "full-access") return "Full access: it acts without asking anyone.";
  if (level === "autonomous") return "It acts by itself, and asks only for the few things that always need a person.";
  const alone = kinds.filter((kind) => kind.state === "by-itself").length;
  if (alone > 0) return `It does ${alone === 1 ? "one thing" : `${alone} things`} by itself, and asks before everything else that leaves BotDesk.`;
  const isNew = kinds.length === 0 && Object.values(counts).every((n) => n === 0);
  return isNew ? "New. It asks before everything that leaves BotDesk." : "It asks before everything that leaves BotDesk.";
}
