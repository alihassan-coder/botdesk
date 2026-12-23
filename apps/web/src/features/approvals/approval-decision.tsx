import { Check, Clock, PencilLine, X } from "lucide-react";
import { TimeAgo } from "@/components/time-ago";
import { useCurrentUser, useUser } from "@/data/store";
import type { Approval, ApprovalStatus } from "@/data/types";

type Decided = Exclude<ApprovalStatus, "pending">;

export const DECISION_ICON: Record<Decided, React.ReactNode> = {
  approved: <Check className="size-3.5 shrink-0 text-success" aria-hidden />,
  edited: <PencilLine className="size-3.5 shrink-0 text-success" aria-hidden />,
  denied: <X className="size-3.5 shrink-0 text-destructive" aria-hidden />,
  expired: <Clock className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />,
};

const LINE: Record<Decided, { text: (who: string) => string; already: (who: string) => string; settled: (who: string) => string }> = {
  approved: {
    text: (who) => `Approved by ${who}`,
    already: (who) => `${who} already approved this, so your changes weren't used.`,
    settled: (who) => `${who} already approved this, and the bot carried on.`,
  },
  edited: {
    text: (who) => `Edited and approved by ${who}`,
    already: (who) => `${who} already edited and approved this, so your changes weren't used.`,
    settled: (who) => `${who} already changed some details and approved this, and the bot carried on.`,
  },
  denied: {
    text: (who) => `Denied by ${who}`,
    already: (who) => `${who} already denied this, so your changes weren't used.`,
    settled: (who) => `${who} already denied this, so the bot didn't do it.`,
  },
  expired: {
    text: () => "Expired, so the bot didn't do it",
    already: () => "This expired before your changes were sent.",
    settled: () => "Nobody answered in time, so the bot didn't do it. Ask it again in the chat if you still want it.",
  },
};

/** Who decided, as the card says it: "you", a teammate's name, or "a teammate". */
function useDecider(approval: Approval): { who: string; isMe: boolean } {
  const me = useCurrentUser();
  const decider = useUser(approval.decidedBy);
  const isMe = approval.decidedBy !== undefined && approval.decidedBy === me.id;
  return { who: isMe ? "you" : (decider?.name ?? approval.decidedByName ?? "a teammate"), isMe };
}

const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/**
 * Someone else decided while you were editing: "Omar already approved this, so your changes
 * weren't used." Empty when it was you, or while it still waits.
 */
export function useAlreadyDecidedText(approval: Approval): string {
  const { who, isMe } = useDecider(approval);
  if (approval.status === "pending" || isMe) return "";
  return capitalize(LINE[approval.status].already(who));
}

/** For a page opened after it was settled (a notification tapped late): who did what, whoever it was. */
export function useSettledText(approval: Approval): string {
  const { who } = useDecider(approval);
  return approval.status === "pending" ? "" : capitalize(LINE[approval.status].settled(who));
}

/**
 * After a decision: "Approved by you · 5m", "Edited and approved by Sara · 1h", "Denied by Ali"…
 * It takes focus (tabIndex -1) once you've decided, so keyboard users aren't left on a button
 * that's gone. It renders inside the card's live region, which announces it.
 */
export function ApprovalDecision({ approval, ref }: { approval: Approval; ref?: React.Ref<HTMLParagraphElement> }) {
  const { who } = useDecider(approval);
  if (approval.status === "pending") return null;
  const line = LINE[approval.status];

  return (
    <p
      ref={ref}
      tabIndex={-1}
      className="mt-2 flex items-center gap-1.5 rounded-sm text-xs text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
    >
      {DECISION_ICON[approval.status]} {line.text(who)}
      {approval.decidedAt && (
        <>
          {" · "}
          <TimeAgo iso={approval.decidedAt} />
        </>
      )}
    </p>
  );
}
