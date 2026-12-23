import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { actions, useCurrentUser, useIsNewestOffer, useOrg } from "@/data/store";
import type { Message, ReceiptPart } from "@/data/types";

/**
 * The question under a receipt when another company's AI could check the work too (ADR 0041). It gets to
 * read the work, so an owner or admin is asked, by the company's name, until anyone has answered once. It
 * stands under a chat's newest such receipt only. Your answer takes the question's place, and the focus.
 */
export function MayTheyCheck({ offer, message }: { offer: NonNullable<ReceiptPart["offer"]>; message: Message }) {
  const { checkersAnswered } = useOrg();
  const canAnswer = useCurrentUser().role !== "member";
  const isNewest = useIsNewestOffer(message);
  const [saving, setSaving] = useState(false);
  const [answered, setAnswered] = useState<"yes" | "no" | null>(null);
  const answerLine = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (answered) answerLine.current?.focus();
  }, [answered]);

  if (answered) {
    return (
      <p ref={answerLine} tabIndex={-1} className="mt-2 text-xs text-pretty text-muted-foreground outline-none">
        {answered === "yes" ? `${offer.name} checks from the next answer on.` : `${offer.name} won't check.`} You can change that in Settings, Models &amp; keys.
      </p>
    );
  }
  if (!saving && (checkersAnswered || !canAnswer || !isNewest)) return null;

  const answer = async (allowed: boolean) => {
    setSaving(true);
    const result = await actions.answerChecker(offer.reader, allowed);
    setSaving(false);
    if (result.ok) setAnswered(allowed ? "yes" : "no");
    else toast.error(result.error);
  };

  return (
    <div role="group" aria-label={`Let ${offer.name} check your bots' work?`} className="mt-2 flex max-w-prose flex-col gap-2 rounded-md border px-3 py-2.5 text-sm">
      <p className="text-pretty">
        <span className="font-medium">Let {offer.name} ({offer.company}) check your bots&apos; work?</span>{" "}
        <span className="text-muted-foreground">Another company&apos;s AI finds more mistakes. It will read what was asked and the chat before it, the bot&apos;s instructions, what the bot read, did and answered, and what it asks you to approve.</span>
      </p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" className="max-sm:h-11" disabled={saving} onClick={() => void answer(true)}>Yes, let it check</Button>
        <Button size="sm" variant="outline" className="max-sm:h-11" disabled={saving} onClick={() => void answer(false)}>No</Button>
      </div>
    </div>
  );
}
