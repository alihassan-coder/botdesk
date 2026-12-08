import type { RiskClass } from "@/data/types";
import type { TEAM } from "./team";

/*
 * The jobs a visitor can give the team in the hero's hand-off scene. Each one is a short,
 * believable story: your message, three teammates who each take a task, and the one risky
 * step the last teammate stops to ask you about. Numbers are about the visitor's own work
 * (their inbox, their leads), never about BotDesk. "Job" is the page's plain word for what you
 * ask the team ("Give a job to your own team"), not a queue Job from GLOSSARY.md.
 */
export type TeamBot = keyof typeof TEAM;

/** A teammate that does its task and comes back done. */
export interface Helper {
  bot: TeamBot;
  /** Its line while it works, and once it's done. */
  doing: string;
  done: string;
}

/** The teammate whose last step needs your approval. */
export interface Asker {
  bot: TeamBot;
  doing: string;
  /** Its line once you approve, or deny. */
  approved: string;
  denied: string;
}

export interface HandoffJob {
  id: string;
  /** The job's name in the picker, and a one-word name for phones. */
  label: string;
  short: string;
  /** What you write to Chief. */
  message: string;
  /** For the screen-reader summary: "You ask Chief to {ask}." and "... before {risky}." */
  ask: string;
  risky: string;
  /** Two helpers, then the asker; the scene draws the approval line from the asker. */
  mates: [Helper, Helper, Asker];
  /** Chief's reply in the thread, before and after you decide. */
  chief: { reply: string; approved: string; denied: string };
  approval: {
    risk: RiskClass;
    title: string;
    detail: string;
    /** The line that replaces the buttons, and is announced. */
    approved: string;
    denied: string;
  };
}

export const JOBS: readonly HandoffJob[] = [
  {
    id: "meeting",
    label: "Meeting prep",
    short: "Meeting",
    message: "Get me ready for Thursday's Globex meeting.",
    ask: "get you ready for Thursday's Globex meeting",
    risky: "it sends an email",
    mates: [
      { bot: "researcher", doing: "Reading about Globex", done: "Brief ready" },
      { bot: "sales", doing: "Pulling the deal history", done: "Deal history ready" },
      { bot: "inbox", doing: "Drafting a reply to Vicky", approved: "Reply sent", denied: "Kept the reply as a draft" },
    ],
    chief: {
      reply: "On it. Three tasks.",
      approved: "All done. Your notes for Thursday are in Files.",
      denied: "Okay, the reply to Vicky stays a draft. Your notes are in Files.",
    },
    approval: {
      risk: "external-send",
      title: "Send reply to Vicky (Globex)",
      detail: "Confirms the Thursday call and attaches the pricing sheet.",
      approved: "Approved by you. Inbox Manager sent the reply.",
      denied: "Denied by you. Nothing was sent.",
    },
  },
  {
    id: "inbox",
    label: "Inbox cleanup",
    short: "Inbox",
    message: "Clean up my inbox before Monday.",
    ask: "clean up your inbox before Monday",
    risky: "it archives 340 emails",
    mates: [
      { bot: "researcher", doing: "Skimming 31 newsletters", done: "Digest ready" },
      { bot: "expenses", doing: "Finding receipts", done: "Filed 14 receipts" },
      { bot: "inbox", doing: "Sorting your inbox", approved: "Archived 340 emails", denied: "Left your inbox as it was" },
    ],
    chief: {
      reply: "On it. Three tasks, one inbox.",
      approved: "All done. 18 emails still need you.",
      denied: "Okay, nothing was archived. The digest is in Files.",
    },
    approval: {
      risk: "write-external",
      title: "Archive 340 emails",
      detail: "Old newsletters and alerts. They stay in All Mail.",
      approved: "Approved by you. Inbox Manager archived 340 emails.",
      denied: "Denied by you. Nothing was archived.",
    },
  },
  {
    id: "leads",
    label: "New leads",
    short: "Leads",
    message: "Find 20 new leads like Globex.",
    ask: "find 20 new leads like Globex",
    risky: "it sends 20 emails",
    mates: [
      { bot: "researcher", doing: "Searching the web", done: "Found 23 companies" },
      { bot: "inbox", doing: "Checking who you know", done: "Skipped 3 you know" },
      { bot: "sales", doing: "Writing 20 intro emails", approved: "Sent 20 emails", denied: "Kept the 20 drafts" },
    ],
    chief: {
      reply: "On it. Three tasks, 20 leads.",
      approved: "All done. Your 20 leads are in Files.",
      denied: "Okay, the emails stay drafts. Your leads are in Files.",
    },
    approval: {
      risk: "external-send",
      title: "Send 20 intro emails",
      detail: "One to each new lead, each written for them.",
      approved: "Approved by you. Sales Outbound sent 20 emails.",
      denied: "Denied by you. Nothing was sent.",
    },
  },
];
