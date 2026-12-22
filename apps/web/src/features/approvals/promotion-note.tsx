import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useBot, useCurrentUser } from "@/data/store";
import type { Promotion, PromotionAnswer } from "@/data/types";
import { cn } from "@/lib/utils";
import { lostBecause, promotionOutcome, promotionQuestion } from "@/lib/trust-text";

const ANSWERS: { answer: PromotionAnswer; label: string; variant: "default" | "outline" | "ghost" }[] = [
  { answer: "yes", label: "Yes", variant: "default" },
  { answer: "not-yet", label: "Not yet", variant: "outline" },
  { answer: "never", label: "Never", variant: "ghost" },
];

/** 44 px to touch, the usual small button from `sm` up. */
export const TOUCH = "min-h-11 px-4 sm:min-h-0 sm:px-2.5";

interface PromotionNoteProps {
  promotion: Promotion;
  className?: string;
  /** As you answer, and null if it didn't go through: the bot's page keeps the sentence once the question is gone. */
  onAnswer?: (answer: PromotionAnswer | null) => void;
}

/**
 * What a decision led to (ADR 0041), under the card it was about and on the bot's page. The bot asks, in
 * its own words, whether it may do this by itself; your answer swaps in place for one sentence saying what
 * happens now. Or a correction took that back, and it says so with a way to give it back.
 *
 * It never opens by itself or stops anything: the approval above is already decided. It sits in a live
 * region, so a question is announced, and answering moves focus to the sentence that replaces the buttons.
 */
export function PromotionNote({ promotion, className, onAnswer }: PromotionNoteProps) {
  const me = useCurrentUser();
  const botName = useBot(promotion.botId)?.name ?? "This bot";
  const [sending, setSending] = useState<PromotionAnswer | null>(null);
  const line = useRef<HTMLParagraphElement>(null);
  const answeredHere = useRef(false);

  useEffect(() => {
    if (!answeredHere.current || promotion.status === "offered") return;
    answeredHere.current = false;
    line.current?.focus();
  }, [promotion.status]);

  async function answer(said: PromotionAnswer) {
    setSending(said);
    answeredHere.current = true;
    onAnswer?.(said);
    const result = await actions.answerPromotion(promotion.botId, promotion.id, said);
    setSending(null);
    if (result.ok) return;
    answeredHere.current = false;
    onAnswer?.(null);
    toast.error(result.error);
  }

  const isAsking = promotion.status === "offered" && promotion.canAnswer;
  const isLost = promotion.status === "lost";
  const text = isAsking
    ? `“${promotionQuestion(promotion)}”`
    : isLost
      ? `“I'll ask first again, because ${lostBecause(promotion, me.id, { here: true, self: "me" })}.”`
      : promotionOutcome(promotion, botName);

  return (
    <div aria-live="polite" className={cn("text-[13px]", className)}>
      {text && (
        <p ref={line} tabIndex={-1} className="rounded-sm text-pretty outline-none focus-visible:ring-2 focus-visible:ring-ring/50">
          {text}
        </p>
      )}
      {isAsking && (
        <>
          {promotion.stillAsksWhenTainted && (
            <p className="mt-1 text-xs text-muted-foreground">It still asks once it has read outside text, like an email or a web page.</p>
          )}
          <div role="group" aria-label={`Answer ${botName}`} className="mt-2.5 flex flex-wrap gap-2">
            {ANSWERS.map(({ answer: said, label, variant }) => (
              <Button key={said} size="sm" variant={variant} className={TOUCH} onClick={() => void answer(said)} disabled={sending !== null}>
                {sending === said && <Spinner />} {label}
              </Button>
            ))}
          </div>
        </>
      )}
      {isLost && promotion.canAnswer && (
        <Button size="sm" variant="outline" className={cn("mt-2.5", TOUCH)} onClick={() => void answer("yes")} disabled={sending !== null}>
          {sending !== null && <Spinner />} Give it back
        </Button>
      )}
    </div>
  );
}
