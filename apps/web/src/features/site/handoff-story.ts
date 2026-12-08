import type { Mood } from "@botdesk/characters";
import type { HandoffJob, Helper } from "./handoff-jobs";
import { TEAM } from "./team";
import type { Decision } from "./use-handoff-timeline";

/*
 * What each bot is doing at each step of the hand-off scene (see use-handoff-timeline.ts),
 * as a face and a line of text, for the job being played. The text always says it, so the
 * light is never the only sign.
 */
export interface BotState {
  mood: Mood;
  line: string;
}

export interface SceneStory {
  chief: BotState;
  /** The three teammates in the job's order; the third is the one that asks you. */
  mates: [BotState, BotState, BotState];
}

export function storyAt(job: HandoffJob, step: number, decision: Decision): SceneStory {
  const helper = ({ doing, done }: Helper): BotState =>
    step >= 5 ? { mood: "done", line: done } : step >= 4 ? { mood: "working", line: doing } : { mood: "ready", line: "Ready" };
  const [first, second, asker] = job.mates;

  return {
    chief:
      decision === "approved"
        ? { mood: "done", line: "All done" }
        : decision === "denied"
          ? { mood: "ready", line: "Ready" }
          : step >= 6
            ? { mood: "ready", line: "Waiting on you" }
            : step >= 3
              ? { mood: "working", line: "Handing out 3 tasks" }
              : step >= 2
                ? { mood: "thinking", line: "Thinking" }
                : { mood: "ready", line: "Ready" },
    mates: [
      helper(first),
      helper(second),
      decision === "approved"
        ? { mood: "done", line: asker.approved }
        : decision === "denied"
          ? { mood: "ready", line: asker.denied }
          : step >= 6
            ? { mood: "approval", line: "Needs your approval" }
            : step >= 4
              ? { mood: "working", line: asker.doing }
              : { mood: "ready", line: "Ready" },
    ],
  };
}

/** What Chief says in the thread, once it has read your message. */
export function chiefSays(job: HandoffJob, decision: Decision): string {
  if (decision === "approved") return job.chief.approved;
  if (decision === "denied") return job.chief.denied;
  return job.chief.reply;
}

/** The whole story in one paragraph, for screen readers. */
export function storySummary(job: HandoffJob): string {
  const [a, b, c] = job.mates.map((mate) => TEAM[mate.bot].name);
  return `You ask Chief to ${job.ask}. Chief hands three tasks to ${a}, ${b} and ${c}. Two come back done; ${c} stops to ask you before ${job.risky}.`;
}
