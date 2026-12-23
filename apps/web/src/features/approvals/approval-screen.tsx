"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { CheckCheck, CircleHelp, TriangleAlert, type LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Spinner } from "@/components/ui/spinner";
import { actions, useApproval, useAuthStatus, useBotsLoading, useOrg, usePendingApprovalCount } from "@/data/store";
import type { Approval } from "@/data/types";
import { PageHeader } from "@/features/shell/page-header";
import { useSettledText } from "./approval-decision";
import { ApprovalEntry } from "./approval-entry";

/**
 * /approvals/<id> — one request by itself: what a notification on your phone opens (ADR 0048). You see
 * exactly what the bot wants to do and decide here. When it was settled before you came, it says by whom,
 * so nobody wonders whether they missed something.
 */
export function ApprovalScreen({ approvalId }: { approvalId: string }) {
  const { answer, retry } = useLoadApproval(approvalId);
  const approval = useApproval(approvalId);
  const botsLoading = useBotsLoading();

  return (
    <div className="flex h-full flex-col">
      <PageHeader title="Approval">
        <Button asChild variant="ghost" size="sm" className="pointer-coarse:h-11"><Link href="/approvals">All approvals</Link></Button>
      </PageHeader>
      <div className="flex-1 overflow-y-auto scroll-pb-6">
        <div className="mx-auto flex max-w-2xl flex-col gap-6 p-4 pb-10 md:p-8">
          {answer === null || botsLoading ? (
            <div className="flex justify-center py-16" aria-busy="true">
              <Spinner className="size-5 text-muted-foreground" />
              <span className="sr-only">Loading the request…</span>
            </div>
          ) : answer.ok && approval ? (
            <Found approval={approval} settledBefore={answer.status !== "pending"} />
          ) : !answer.ok && !answer.notFound ? (
            <Message icon={TriangleAlert} title="Couldn't load this request" text={answer.error}>
              <Button variant="outline" className="pointer-coarse:h-11" onClick={retry}>Try again</Button>
            </Message>
          ) : (
            <Message icon={CircleHelp} title="This request isn't here" text="Its chat may be gone, or it belongs to a team or chat you're not in.">
              <WhereNext />
            </Message>
          )}
        </div>
      </div>
    </div>
  );
}

/** The newest state, asked for when the page opens, and again when you switch organization. */
function useLoadApproval(approvalId: string) {
  const authStatus = useAuthStatus();
  const orgId = useOrg().id;
  const [attempt, setAttempt] = useState(0);
  const key = `${orgId}:${approvalId}:${attempt}`;
  const [loaded, setLoaded] = useState<{ key: string; answer: Awaited<ReturnType<typeof actions.loadApproval>> } | null>(null);
  useEffect(() => {
    if (authStatus !== "signed-in") return;
    let current = true;
    void actions.loadApproval(approvalId).then((answer) => {
      if (current) setLoaded({ key, answer });
    });
    return () => {
      current = false;
    };
  }, [authStatus, approvalId, key]);
  return { answer: loaded?.key === key ? loaded.answer : null, retry: () => setAttempt((n) => n + 1) };
}

function Found({ approval, settledBefore }: { approval: Approval; settledBefore: boolean }) {
  const settled = useSettledText(approval);
  return (
    <>
      {settledBefore && (
        <div role="status" className="flex items-start gap-3">
          <CheckCheck className="mt-0.5 size-5 shrink-0 text-success" aria-hidden />
          <div>
            <h2 className="font-semibold tracking-tight">Nothing left to do here</h2>
            <p className="mt-0.5 text-sm text-muted-foreground">{settled}</p>
          </div>
        </div>
      )}
      <ApprovalEntry approval={approval} />
      {approval.status !== "pending" && <WhereNext threadId={approval.threadId} />}
    </>
  );
}

/** After deciding: the next one that waits, or the chat the bot goes on in. */
function WhereNext({ threadId }: { threadId?: string }) {
  const waiting = usePendingApprovalCount();
  return (
    <div className="flex flex-wrap gap-2">
      {waiting > 0 && (
        <Button asChild className="pointer-coarse:h-11"><Link href="/approvals">{waiting === 1 ? "See the one still waiting" : `See the ${waiting} still waiting`}</Link></Button>
      )}
      {threadId ? (
        <Button asChild variant="outline" className="pointer-coarse:h-11"><Link href={`/chat/${threadId}`}>Open the chat</Link></Button>
      ) : (
        waiting === 0 && <Button asChild variant="outline" className="pointer-coarse:h-11"><Link href="/home">Go home</Link></Button>
      )}
    </div>
  );
}

function Message({ icon: Icon, title, text, children }: { icon: LucideIcon; title: string; text: string; children: React.ReactNode }) {
  return (
    <Empty role="alert">
      <EmptyHeader>
        <EmptyMedia variant="icon"><Icon /></EmptyMedia>
        <EmptyTitle>{title}</EmptyTitle>
        <EmptyDescription>{text}</EmptyDescription>
      </EmptyHeader>
      <EmptyContent>{children}</EmptyContent>
    </Empty>
  );
}
