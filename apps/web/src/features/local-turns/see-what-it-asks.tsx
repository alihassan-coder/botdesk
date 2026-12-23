import Link from "next/link";
import { usePendingApprovalOf } from "@/data/store";
import { LineButton } from "./line-button";

/** From the waiting line to the approval it waits for: its card in the chat, or the Approvals page when that isn't loaded. */
export function SeeWhatItAsks({ runId }: { runId: string }) {
  const approvalId = usePendingApprovalOf(runId);
  if (!approvalId) {
    return (
      <LineButton asChild>
        <Link href="/approvals">See what it asks</Link>
      </LineButton>
    );
  }
  return <LineButton onClick={() => showCard(approvalId)}>See what it asks</LineButton>;
}

/** Focus goes along, so a keyboard or screen-reader user lands on the card too. */
function showCard(approvalId: string) {
  const card = document.getElementById(`approval-${approvalId}`);
  const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  card?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "center" });
  card?.focus({ preventScroll: true });
}
