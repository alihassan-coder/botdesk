import { Inbox, MessagesSquare, Plug, Repeat, SlidersHorizontal, type LucideIcon } from "lucide-react";

/** The screens of the app the product window can show, in the order the tabs list them. */
export type TourView = "chat" | "approvals" | "routines" | "apps" | "bot";

export interface TourStop {
  view: TourView;
  /** The tab's words: what BotDesk does, said as what you do with it. */
  label: string;
  icon: LucideIcon;
  /** The same screen in words, for screen readers (the window itself is a picture). */
  description: string;
}

export const TOUR: TourStop[] = [
  {
    view: "chat",
    label: "Ask your team",
    icon: MessagesSquare,
    description:
      "The chat with Chief. You ask it to line up tonight's outbound; Chief hands the drafting to Sales Outbound, pulls flagged accounts from Inbox Manager, ticks off each part, queues 36 drafts on its computer and makes the job a weekly routine. Every bot in the sidebar has its own chat, and you can message any of them.",
  },
  {
    view: "approvals",
    label: "Approve risky steps",
    icon: Inbox,
    description:
      "Approvals: three requests wait for your OK. Inbox Manager wants to reply to Vicky at Globex and decline a demo from Initech, each email shown in full with Approve, Edit and Deny; Bug Fixer needs you to take over and log in to staging. Decided requests move to the Decided tab.",
  },
  {
    view: "routines",
    label: "Run on a schedule",
    icon: Repeat,
    description:
      "Routines: overnight outbound every Monday at 11 PM, made from a chat; morning triage on weekdays at 7 AM and weekly expenses on Fridays at 5 PM, both recorded by watching you. Each can be switched off, run now, edited or deleted.",
  },
  {
    view: "apps",
    label: "Work in your apps",
    icon: Plug,
    description:
      "Connect apps: Gmail is connected, with what bots can do in it and the risk of each action. Any remote MCP server can be added by its link, and the official MCP servers, such as Google Calendar, Slack, GitHub, Linear and Notion, are one click away.",
  },
  {
    view: "bot",
    label: "Set each bot's limits",
    icon: SlidersHorizontal,
    description:
      "Chief's details beside its chat: its AI model, its security level (ask before acting), its computer (files and a browser), a monthly budget of $80 with $31.40 spent, the tools it may use with the risk of each, and what it remembers, which you can remove.",
  },
];
