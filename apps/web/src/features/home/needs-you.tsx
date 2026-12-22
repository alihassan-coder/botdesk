import type { AwayCheck } from "@/data/types";
import { ApprovalCard } from "@/features/approvals/approval-card";
import { AwayGroup } from "./away-group";
import { CheckRow } from "./check-row";

/** What waits for you, decided right here: the same approval cards as in the chats, and runs to check. */
export function NeedsYou({ approvalIds, checks, foldAt }: { approvalIds: string[]; checks: AwayCheck[]; foldAt: number }) {
  return (
    <AwayGroup title="Needs you" total={approvalIds.length + checks.length} foldAt={foldAt}>
      {checks.map((check) => <CheckRow key={check.runId} check={check} />)}
      {approvalIds.map((id) => <li key={id}><ApprovalCard approvalId={id} /></li>)}
    </AwayGroup>
  );
}
