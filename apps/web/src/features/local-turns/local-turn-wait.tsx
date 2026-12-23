import type { ReactNode } from "react";
import { useWaitingRun } from "@/data/store";
import type { Message } from "@/data/types";
import { waitOf } from "@/lib/local-waits";
import { WaitedNote } from "./waited-note";
import { WaitingLine } from "./waiting-line";

/**
 * A reply that waits and then carries on (ADR 0040), in one place under its words: while it waits, the
 * waiting line instead of the working one (`children`); when it's finished, what it waited for.
 */
export function LocalTurnWait({ message, children }: { message: Message; children?: ReactNode }) {
  const waiting = useWaitingRun(message.id);
  // Keyed by the wait, so a button pressed in one isn't still pressed in the next.
  if (waiting) return <WaitingLine key={`${waiting.localTurn!.agent} ${waitOf(waiting.localTurn)}`} run={waiting} hasWork={hasWork(message)} />;
  if (message.waited && message.status !== "streaming") return <WaitedNote waited={message.waited} threadId={message.threadId} />;
  return children;
}

/** Something is in the reply already: words, a step, a card. */
const hasWork = (message: Message) => message.parts.some((p) => p.type !== "text" || p.text.trim() !== "");
