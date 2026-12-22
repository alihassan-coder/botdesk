import { useCurrentUser } from "@/data/store";
import type { Approval } from "@/data/types";
import { recordLine } from "@/lib/trust-text";

/**
 * One quiet line on a waiting card, when the record helps you decide (ADR 0041): "You've approved 7 of
 * these in a row", or "You denied this last time: wrong attachment".
 */
export function ApprovalRecord({ approval }: { approval: Approval }) {
  const me = useCurrentUser();
  const line = approval.record ? recordLine(approval.record, me.id) : null;
  if (!line) return null;
  return <p className="mt-3 text-xs break-words text-muted-foreground">{line}</p>;
}
