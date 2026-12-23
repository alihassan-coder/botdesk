import type { Metadata } from "next";
import { Suspense } from "react";
import { PageSkeleton } from "@/components/page-skeletons";
import { ApprovalScreen } from "@/features/approvals/approval-screen";

export const metadata: Metadata = { title: "Approval" };

/** One approval: what a notification on your phone opens. The screen gets the id once params resolve, as in chat/[threadId]. */
export default function ApprovalPage({ params }: PageProps<"/approvals/[approvalId]">) {
  return <Suspense fallback={<PageSkeleton label="Loading the request" />}>{params.then(({ approvalId }) => <ApprovalScreen approvalId={approvalId} />)}</Suspense>;
}
