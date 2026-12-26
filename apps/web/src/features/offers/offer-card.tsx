import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Check, Repeat } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useBot, useOrg, useRoutine } from "@/data/store";
import type { ID, Offer } from "@/data/types";
import { PartCard } from "@/features/messages/part-card";
import { useNow } from "@/hooks/use-now";
import { changeItFirstPath, everyWords, offerOutcome, whatItNoticed, whatStaysTrue } from "@/lib/offer-text";
import { strictestLevel } from "@/lib/security-level";

/**
 * A bot noticed that you keep asking for the same thing at the same time, and offers to do it by itself (ADR 0065).
 * You read what it noticed, the exact words it would work from, and what stays true; a yes makes an ordinary
 * routine. Nothing happens until then. Answering moves focus to the line that says what happens now.
 */
export function OfferCard({ offer, threadId }: { offer: Offer; threadId: ID }) {
  const bot = useBot(offer.botId);
  const botName = bot?.name ?? "This bot";
  const { maxSecurityLevel } = useOrg();
  const routine = useRoutine(offer.routineId ?? "");
  const now = useNow();
  const [sending, setSending] = useState<"yes" | "no" | null>(null);
  const [problem, setProblem] = useState<string>();
  const line = useRef<HTMLParagraphElement>(null);
  const answeredHere = useRef(false);
  const isOpen = offer.status === "open";

  useEffect(() => {
    // The button you used is gone: carry on from the line that took its place.
    if (!answeredHere.current || isOpen) return;
    answeredHere.current = false;
    line.current?.focus();
  }, [offer.status, isOpen]);

  async function answer(said: "yes" | "no") {
    setSending(said);
    setProblem(undefined);
    answeredHere.current = true;
    const result = await actions.answerOffer(offer.id, said, { threadId });
    setSending(null);
    if (result.ok) return;
    answeredHere.current = false;
    setProblem(result.error);
  }

  return (
    <PartCard role="group" aria-label={`Offer: ${offer.name}`} className={isOpen ? "border-brand/40 ring-4 ring-brand/5" : undefined}>
      <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-brand">
        <Repeat className="size-3.5 shrink-0" aria-hidden /> {isOpen ? `${botName} offers` : `Offer from ${botName}`}
      </p>
      {isOpen && (
        <>
          <p className="text-pretty">{now !== null && whatItNoticed(offer, now)}</p>
          <h3 className="font-medium text-pretty">Should I do it by myself {everyWords(offer.cron)}?</h3>
        </>
      )}
      <blockquote className="mt-2 rounded-xl bg-muted/60 p-3 text-[15px] leading-snug whitespace-pre-wrap wrap-anywhere">{offer.words}</blockquote>
      {isOpen && bot && (
        <p className="mt-2 text-xs text-pretty text-muted-foreground">
          These are the words it works from each time. {whatStaysTrue(strictestLevel(maxSecurityLevel, bot.securityLevel), bot.modelId)}
        </p>
      )}
      {/* Always mounted, so what became of it is announced. */}
      <div aria-live="polite">
        {!isOpen && (
          <p ref={line} tabIndex={-1} className="mt-2 rounded-sm text-[13px] text-pretty text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/50">
            {offerOutcome(offer, botName, routine)}
          </p>
        )}
        {problem && offer.status !== "accepted" && <p className="mt-2 text-[13px] text-pretty text-destructive">{problem}</p>}
      </div>
      <Answers offer={offer} threadId={threadId} sending={sending} onAnswer={(said) => void answer(said)} />
    </PartCard>
  );
}

interface AnswersProps {
  offer: Offer;
  threadId: ID;
  sending: "yes" | "no" | null;
  onAnswer: (said: "yes" | "no") => void;
}

/** Yes, Change it first and No thanks; after a yes the way to its routine, after a no the way back. */
function Answers({ offer, threadId, sending, onAnswer }: AnswersProps) {
  const busy = sending !== null;
  if (offer.status === "accepted") {
    if (!offer.routineId) return null;
    return <Button asChild size="sm" variant="outline" className="mt-2.5 max-sm:h-11"><Link href="/routines">See your routines</Link></Button>;
  }
  if (offer.status === "declined") {
    return (
      <Button size="sm" variant="outline" className="mt-2.5 max-sm:h-11" disabled={busy} onClick={() => onAnswer("yes")}>
        {busy && <Spinner />} Do it after all
      </Button>
    );
  }
  return (
    <div className="mt-3 flex flex-wrap gap-2">
      <Button size="sm" className="max-sm:h-11" disabled={busy} onClick={() => onAnswer("yes")}>
        {sending === "yes" ? <Spinner /> : <Check />} Yes
      </Button>
      <Button asChild size="sm" variant="outline" className="max-sm:h-11">
        <Link href={changeItFirstPath(offer.id, threadId)}>Change it first</Link>
      </Button>
      <Button size="sm" variant="ghost" className="max-sm:h-11" disabled={busy} onClick={() => onAnswer("no")}>
        {sending === "no" && <Spinner />} No thanks
      </Button>
    </div>
  );
}
