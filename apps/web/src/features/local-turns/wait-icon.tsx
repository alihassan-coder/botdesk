import { CircleCheck, Hourglass, Laptop, MessageCircleQuestionMark, UsersRound, type LucideIcon } from "lucide-react";
import type { LocalWaitReason } from "@/data/types";

const ICONS: Record<LocalWaitReason, LucideIcon> = {
  limit: Hourglass, ask: Hourglass, offline: Laptop, lost: Laptop, approval: MessageCircleQuestionMark, teammate: UsersRound, call: CircleCheck,
};

/** What a local turn waits for, as an icon next to the words that say it. */
export function WaitIcon({ reason }: { reason: LocalWaitReason }) {
  const Icon = ICONS[reason];
  return <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />;
}
