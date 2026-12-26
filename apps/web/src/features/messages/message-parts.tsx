import { useWaitingRun } from "@/data/store";
import type { Message, MessagePart, SlashCommandPart, ToolCallPart as ToolCallPartData } from "@/data/types";
import { standsOut } from "@/lib/tool-words";
import { ApprovalCard } from "@/features/approvals/approval-card";
import { FollowUpPart } from "@/features/follow-ups/follow-up-part";
import { LessonPart } from "@/features/lessons/lesson-part";
import { OfferPart } from "@/features/offers/offer-part";
import { CheckingLine } from "@/features/receipts/checking-line";
import { ReceiptPart } from "@/features/receipts/receipt-part";
import { ComputerTaskPart } from "./computer-task-part";
import { QuestionPart } from "./question-part";
import { ReasoningPart } from "./reasoning-part";
import { FilePart } from "./file-part";
import { MadeFilePart } from "./made-file-part";
import { HelpersPart } from "./helpers-part";
import { HandoffPart } from "./handoff-part";
import { RoutineCreatedPart } from "./small-parts";
import { TextPart } from "./text-part";
import { ToolCallPart, previewOf } from "./tool-call-part";
import { ToolSteps } from "./tool-steps";
import { WorkLogPart } from "./work-log-part";

/** A preview's link and a step that changed something (or may have) stay in view; every other step can fold away with its neighbours. */
const folds = (part: MessagePart | undefined): part is ToolCallPartData =>
  part?.type === "tool-call" && !standsOut(part) && !previewOf(part);

/** What tells a card from the others while a reply grows; the rest go by their place. */
function ownKey(part: MessagePart): string | undefined {
  switch (part.type) {
    case "approval": return part.approvalId;
    case "tool-call": return part.toolExecutionId;
    case "handoff": return part.taskId;
    case "helpers": return part.id;
    case "follow-up": return part.followUpId;
  }
}

/**
 * Turns each part of a message into its card. This switch is the one place that
 * knows every part type; TypeScript complains here if a new type is added and not handled.
 * Tool calls in a row are one line (`ToolSteps`).
 */
export function MessageParts({ message, isOwn }: { message: Message; isOwn: boolean }) {
  const isStreaming = message.status === "streaming";
  const isWaiting = useWaitingRun(message.id) !== undefined;
  const slashCommand = message.parts.find((p): p is SlashCommandPart => p.type === "slash-command")?.name;

  const parts = message.parts.map((part, index) => {
    // Cards can arrive above the text while a reply streams; stable keys keep their state (an open Edit form).
    const key = ownKey(part) ?? `${message.id}-${index}`;
    switch (part.type) {
      case "text":
        return (
          <TextPart
            key={key}
            part={part}
            isOwn={isOwn}
            isBot={message.author.type === "bot"}
            isStreaming={isStreaming}
            slashCommand={slashCommand}
          />
        );
      case "reasoning":
        return <ReasoningPart key={key} part={part} />;
      case "work-log":
        return <WorkLogPart key={key} part={part} isWorking={isStreaming && !isWaiting} />;
      case "computer-task":
        return <ComputerTaskPart key={key} part={part} />;
      case "approval":
        return <ApprovalCard key={key} approvalId={part.approvalId} />;
      case "tool-call": {
        if (!folds(part)) return <ToolCallPart key={key} part={part} />;
        if (folds(message.parts[index - 1])) return null; // in the line its first step started
        const rest = message.parts.slice(index);
        const end = rest.findIndex((p) => !folds(p));
        return <ToolSteps key={key} steps={(end === -1 ? rest : rest.slice(0, end)).filter(folds)} />;
      }
      case "helpers":
        return <HelpersPart key={key} part={part} />;
      case "question":
        return <QuestionPart key={key} part={part} messageId={message.id} />;
      case "routine-created":
        return <RoutineCreatedPart key={key} part={part} />;
      case "follow-up":
        return <FollowUpPart key={key} part={part} threadId={message.threadId} />;
      case "lesson":
        return <LessonPart key={key} part={part} threadId={message.threadId} />;
      case "offer":
        return <OfferPart key={key} part={part} threadId={message.threadId} />;
      case "file":
        return message.author.type === "bot" ? <MadeFilePart key={key} part={part} /> : <FilePart key={key} part={part} />;
      case "handoff":
        return <HandoffPart key={key} part={part} />;
      case "receipt":
        return <ReceiptPart key={key} part={part} message={message} />;
      case "slash-command":
        return null; // for the bot: the text above already shows the command
      default: {
        const unhandled: never = part;
        return unhandled;
      }
    }
  });
  if (!isStreaming || !message.checking) return parts;
  return [...parts, <CheckingLine key="checking" state={message.checking} />];
}
