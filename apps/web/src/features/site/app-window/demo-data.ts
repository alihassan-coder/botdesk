import type { BotAvatarColor, BotStatus, RiskClass } from "@/data/types";

/*
 * The demo team and its work, as the app's demo shows them (data/mock/fixtures.ts). Copied here
 * rather than imported, because only data/store.ts may read the mock; keep the two in step.
 */

export interface DemoBot {
  id: string;
  name: string;
  handle: string;
  role: string;
  color: BotAvatarColor;
  status: BotStatus;
  line: string;
  /** Unread messages, shown as a count on its row. */
  unread?: number;
  /** The last exchange in its chat, for every bot but Chief (whose chat plays). */
  chat?: { you: string; bot: string };
}

export const CHIEF: DemoBot = {
  id: "chief",
  name: "Chief",
  handle: "chief",
  role: "Chief of staff",
  color: "indigo",
  status: "working",
  line: "Coordinating 3 handoffs",
  unread: 1,
};

export const BOTS: DemoBot[] = [
  {
    id: "inbox", name: "Inbox Manager", handle: "inbox", role: "Email triage", color: "violet", status: "waiting-approval",
    line: "2 replies waiting for you", unread: 2,
    chat: { you: "Clear my inbox before 9.", bot: "Inbox at zero. 31 archived, 6 labelled, and 2 replies need your OK before they go out." },
  },
  {
    id: "sales", name: "Sales Outbound", handle: "sales", role: "Outbound sales", color: "sky", status: "idle",
    line: "36 drafts queued, 0 sent.",
    chat: { you: "Draft openers for tonight's top accounts.", bot: "36 drafts are queued in the sequencer, 0 sent. Each has a Draft badge until you approve." },
  },
  {
    id: "talent", name: "Talent Scout", handle: "talent", role: "Recruiting", color: "emerald", status: "sleeping",
    line: "Sleeping until Monday 9 AM",
    chat: { you: "Find three backend engineers in Berlin.", bot: "3 intros written up in your voice. I'll look again on Monday at 9 AM." },
  },
  {
    id: "expense", name: "Expense Manager", handle: "expenses", role: "Finance ops", color: "amber", status: "idle",
    line: "Report filed. 9 receipts, nothing odd.",
    chat: { you: "File this week's expenses.", bot: "Report filed: 9 receipts, $1,284.50 in all, nothing over $500." },
  },
  {
    id: "bugs", name: "Bug Fixer", handle: "bugs", role: "Engineering", color: "rose", status: "error",
    line: "Lost access to staging",
    chat: { you: "Why is the checkout test failing?", bot: "Staging logged me out mid-run. Can you take over and log in on my computer? Then I'll rerun it." },
  },
];

export const BY_ID: Record<string, DemoBot> = Object.fromEntries([CHIEF, ...BOTS].map((bot) => [bot.id, bot]));

/** A bot as it stands after what the visitor decided: Inbox Manager's count drops, Bug Fixer gets going again. */
export function liveBot(id: string, decided: Record<string, "approved" | "denied">): DemoBot {
  const bot = BY_ID[id];
  if (id === "inbox") {
    const left = APPROVALS.filter((each) => each.botId === "inbox" && !decided[each.id]).length;
    return left
      ? { ...bot, unread: left, line: `${left} ${left === 1 ? "reply" : "replies"} waiting for you` }
      : { ...bot, unread: undefined, status: "idle", line: "Inbox at zero. Nothing waiting." };
  }
  if (id === "bugs" && decided.a_staging === "approved") {
    return { ...bot, status: "working", line: "Running the checkout test again" };
  }
  return bot;
}

export interface DemoApproval {
  id: string;
  botId: string;
  risk: RiskClass;
  title: string;
  detail: string;
  why: string;
  /** The email it would send, or nothing for a takeover. */
  email?: { to: string; subject: string; body: string };
  /** The run read an email or a page first, so the card warns about tricks. */
  readOutside?: boolean;
}

export const APPROVALS: DemoApproval[] = [
  {
    id: "a_vicky", botId: "inbox", risk: "external-send", title: "Send reply to Vicky (Globex)",
    detail: "Confirms the Thursday call and attaches the pricing sheet.",
    why: "Asked because this run read outside content, so anything beyond internal notes needs a person.",
    email: { to: "vicky@globex.com", subject: "Re: Thursday call", body: "Hi Vicky, Thursday at 3 PM works. I've attached our pricing sheet so we can go through it together." },
    readOutside: true,
  },
  {
    id: "a_initech", botId: "inbox", risk: "external-send", title: "Decline vendor demo (Initech)",
    detail: "Politely declines and asks them to check back in Q2.",
    why: "Asked because the bot is set to “Ask before acting”.",
    email: { to: "sales@initech.com", subject: "Re: Quick demo?", body: "Thanks for reaching out. We're not evaluating tools this quarter. Happy to reconnect in Q2." },
  },
  {
    id: "a_staging", botId: "bugs", risk: "credential", title: "Take over to log in to staging",
    detail: "The staging session expired. Log in on the bot's computer so it can keep going.",
    why: "Asked because only a person may type a password.",
  },
];

export interface DemoRoutine {
  id: string;
  botId: string;
  name: string;
  about: string;
  when: string;
  made: "chat" | "recording";
  steps: string[];
  last?: { ok: boolean; text: string };
}

export const ROUTINES: DemoRoutine[] = [
  {
    id: "r_outbound", botId: "chief", name: "Overnight outbound", about: "Pull hot accounts, queue openers, send the top 10 after approval.",
    when: "Every Monday at 11 PM", made: "chat",
    steps: ["Collect priority threads from Inbox Manager", "Ask Sales Outbound for openers", "Skip anyone contacted in the last 30 days", "Ask for approval, then send the top 10"],
  },
  {
    id: "r_triage", botId: "inbox", name: "Morning triage", about: "Archive noise, label, draft replies, park what needs you.",
    when: "Weekdays at 7 AM", made: "recording", steps: ["Open Gmail", "Archive newsletters", "Label customer threads", "Draft replies", "Post a summary"],
    last: { ok: false, text: "Last run is waiting for approval" },
  },
  {
    id: "r_expenses", botId: "expense", name: "Weekly expenses", about: "Find receipts and file the report.",
    when: "Fridays at 5 PM", made: "recording", steps: ["Search Gmail for receipts", "Extract amounts", "File the report", "Flag anything over $500"],
    last: { ok: true, text: "Last run worked" },
  },
];

/** Chief's details panel: the same facts the app's panel lists. */
export const CHIEF_DETAILS = {
  about: "Runs the team. Splits work, assigns it to the right bot, and only pulls you in for judgment calls.",
  facts: [
    ["Model", "Claude Sonnet 5.5"],
    ["Security level", "Ask before acting"],
    ["Computer", "Files and a browser"],
  ],
  memories: ["Thursdays after 2 PM are for customer calls.", "The launch crew ships on Fridays, never on Mondays."],
  tools: [
    { name: "Send email", app: "Gmail", risk: "external-send" as RiskClass },
    { name: "Search the web", app: "Built in", risk: "read" as RiskClass },
    { name: "Create a routine", app: "Built in", risk: "write-internal" as RiskClass },
  ],
};
