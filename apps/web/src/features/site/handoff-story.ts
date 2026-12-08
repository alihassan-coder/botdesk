import type { Mood } from "@botdesk/characters";
import type { Decision } from "./use-handoff-timeline";

/*
 * What each bot is doing at each step of the hand-off scene (see use-handoff-timeline.ts),
 * as a face and a line of text. The text always says it, so the light is never the only sign.
 */
export interface BotState {
  mood: Mood;
  line: string;
}

export type SceneBot = "chief" | "researcher" | "sales" | "inbox";

export function storyAt(step: number, decision: Decision): Record<SceneBot, BotState> {
  const helper = (doing: string, done: string): BotState =>
    step >= 5 ? { mood: "done", line: done } : step >= 4 ? { mood: "working", line: doing } : { mood: "ready", line: "Ready" };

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
    researcher: helper("Reading about Globex", "Brief ready"),
    sales: helper("Pulling the deal history", "Deal history ready"),
    inbox:
      decision === "approved"
        ? { mood: "done", line: "Reply sent" }
        : decision === "denied"
          ? { mood: "ready", line: "Kept the reply as a draft" }
          : step >= 6
            ? { mood: "approval", line: "Needs your approval" }
            : step >= 4
              ? { mood: "working", line: "Drafting a reply to Vicky" }
              : { mood: "ready", line: "Ready" },
  };
}

/** What Chief says in the thread, once it has read your message. */
export function chiefSays(decision: Decision): string {
  if (decision === "approved") return "All done. Your notes for Thursday are in Files.";
  if (decision === "denied") return "Okay, the reply to Vicky stays a draft. Your notes are in Files.";
  return "On it. Three tasks.";
}
