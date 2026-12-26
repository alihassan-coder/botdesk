import { useEffect } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { actions, useIsOfferGone, useOffer } from "@/data/store";
import type { OfferPart as OfferPartData } from "@/data/types";
import { OfferCard } from "./offer-card";

/** The card where a bot offers to do by itself what you keep asking for. It asks for its offer as it appears, so it shows it as it is now. */
export function OfferPart({ part, threadId }: { part: OfferPartData; threadId: string }) {
  const { offerId } = part;
  const offer = useOffer(offerId);
  const isGone = useIsOfferGone(offerId, threadId);
  useEffect(() => void actions.loadOffers(threadId), [threadId, offerId]);
  if (offer) return <OfferCard offer={offer} threadId={threadId} />;
  if (isGone) return null;
  return <Skeleton className="h-40 w-full max-w-[560px] rounded-2xl" aria-label="Loading what the bot offers" />;
}
