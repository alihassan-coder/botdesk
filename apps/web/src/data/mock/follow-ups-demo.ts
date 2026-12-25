import type { FollowUp, FollowUpPart } from "../types";

/**
 * MOCK DATA: bots that come back by themselves (ADR 0054), one of each kind. Only src/data/store.ts imports this,
 * and asks for them when a screen that shows them opens: when they're due counts from the real now.
 */

const HOUR = 3_600_000;
const DAY = 24 * HOUR;

export const part = (followUpId: string): FollowUpPart => ({ type: "follow-up", followUpId });

export const followUps = (now: number): FollowUp[] => {
  const at = (ms: number) => new Date(now + ms).toISOString();
  return [
    {
      id: "fu_price", botId: "b_expense", threadId: "t_expense", requesterId: "u_me", title: "Watch Brightline's price for two users",
      instructions: "Read brightline.example/pricing. If the price for two users is below $30 a month, tell Ali what it costs now and what changed. If not, say nothing new.",
      dueAt: at(20 * HOUR), until: at(12 * DAY), status: "waiting", quietTimes: 3, cameBackAt: at(-4 * HOUR), createdAt: at(-3 * DAY),
    },
    {
      id: "fu_vicky", botId: "b_inbox", threadId: "t_inbox", requesterId: "u_me", title: "Check whether Vicky Tan replied",
      instructions: "Look in the inbox for a reply from Vicky Tan at Globex about the renewal date. If there's one, sum it up for Ali. If not, draft a short, friendly reminder for him to approve.",
      dueAt: at(3 * DAY), status: "waiting", quietTimes: 0, createdAt: at(-20 * 60_000),
    },
    {
      id: "fu_launch", botId: "b_sales", threadId: "t_launch", requesterId: "u_sara", title: "Ask if the launch emails can go out",
      instructions: "Ask Sara whether signup works again. If it does, ask for approval to send the 120 launch emails.",
      dueAt: at(-2 * HOUR), status: "came_back", quietTimes: 0, cameBackAt: at(-2 * HOUR), createdAt: at(-26 * HOUR),
    },
  ];
};
