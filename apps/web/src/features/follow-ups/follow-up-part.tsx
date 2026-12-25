import { Skeleton } from "@/components/ui/skeleton";
import { useFollowUp, useIsFollowUpGone } from "@/data/store";
import type { FollowUpPart as FollowUpPartData } from "@/data/types";
import { FollowUpCard } from "./follow-up-card";

/** The card where a bot set a follow-up. It shows the follow-up as it is now, so it changes when it ran or was cancelled. */
export function FollowUpPart({ part, threadId }: { part: FollowUpPartData; threadId: string }) {
  const followUp = useFollowUp(part.followUpId);
  const isGone = useIsFollowUpGone(part.followUpId, threadId);
  if (followUp) return <FollowUpCard followUp={followUp} />;
  if (isGone) return null;
  return <Skeleton className="h-24 w-full max-w-[560px] rounded-2xl" aria-label="Loading the follow-up" />;
}
