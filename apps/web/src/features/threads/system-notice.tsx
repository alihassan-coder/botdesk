import { Info } from "lucide-react";
import type { Message } from "@/data/types";
import { FollowUpPart } from "@/features/follow-ups/follow-up-part";
import { LessonPart } from "@/features/lessons/lesson-part";
import { RoutineCreatedPart } from "@/features/messages/small-parts";
import { OfferPart } from "@/features/offers/offer-part";

/**
 * A note from BotDesk itself, not from anyone in the chat: "Stopped a chain of bot replies after 3
 * hops" (ADR 0009), "Routine: Morning digest" when a routine starts its run here, or the "Created a
 * routine" card linking to the routines page. A follow-up (ADR 0054) whose bot said nothing where it set it,
 * or that couldn't come back, shows its card. Centred and quiet, so it reads as a status line. A bot asking
 * whether to always do it your way (ADR 0062), or to do by itself what you keep asking for (ADR 0065), is a question for
 * you, so it isn't.
 */
export function SystemNotice({ message }: { message: Message }) {
  const created = message.parts.find((p) => p.type === "routine-created");
  if (created) {
    return (
      <div role="status" className="mx-auto">
        <RoutineCreatedPart part={created} />
      </div>
    );
  }
  const followUp = message.parts.find((p) => p.type === "follow-up");
  if (followUp) {
    return (
      <div className="mx-auto w-full max-w-md">
        <FollowUpPart part={followUp} threadId={message.threadId} />
      </div>
    );
  }
  const lesson = message.parts.find((p) => p.type === "lesson");
  if (lesson) return <LessonPart part={lesson} threadId={message.threadId} />; // the bot asks: it's among its own cards
  const offer = message.parts.find((p) => p.type === "offer");
  if (offer) return <OfferPart part={offer} threadId={message.threadId} />;
  const text = message.parts.flatMap((p) => (p.type === "text" ? [p.text] : [])).join(" ");
  return (
    <p role="status" className="mx-auto flex max-w-md items-center gap-2 rounded-full border bg-muted/50 px-3 py-1.5 text-center text-xs text-muted-foreground">
      <Info className="size-3.5 shrink-0" aria-hidden="true" />
      {text}
    </p>
  );
}
