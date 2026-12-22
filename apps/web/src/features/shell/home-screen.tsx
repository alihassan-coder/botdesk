"use client";

import Link from "next/link";
import { Inbox } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { PageSkeleton } from "@/components/page-skeletons";
import { useBots, useBotsLoading, usePendingApprovalCount } from "@/data/store";
import { AwayReport } from "@/features/home/away-report";
import { useOnboardingRedirect } from "@/features/onboarding/use-onboarding-redirect";
import { HomeDashboard } from "./home-dashboard";
import { BotdeskLockup } from "./logo";
import { ThreadList } from "./thread-list";

/**
 * "/home" — Opens with what your bots did while you were away. On phones this is the home screen: the list of your bots and groups. On tablets and
 * desktops the sidebar already shows that list, so home is your team at a glance: ask a bot
 * something, see what waits for you, which bots are working and what runs next.
 */
export function HomeScreen() {
  const pendingApprovals = usePendingApprovalCount();
  const loading = useBotsLoading();
  const hasBots = useBots().length > 0;
  useOnboardingRedirect();

  return (
    <>
      <div className="flex h-full flex-col md:hidden">
        <header className="flex h-14 shrink-0 items-center gap-2.5 border-b px-4">
          <BotdeskLockup />
          <Button asChild variant="ghost" size="icon-sm" className="relative ml-auto" aria-label={`Approvals, ${pendingApprovals} waiting`}>
            <Link href="/approvals">
              <Inbox />
              {pendingApprovals > 0 && (
                <span className="absolute -top-0.5 -right-0.5 grid size-4 place-items-center rounded-full bg-brand text-[10px] font-semibold text-brand-foreground">
                  {pendingApprovals}
                </span>
              )}
            </Link>
          </Button>
          {/* Opens the full sidebar: routines, apps, marketplace, settings, theme. */}
          <SidebarTrigger aria-label="Menu" />
        </header>
        <div className="flex-1 overflow-y-auto px-2 py-3">
          <AwayReport compact className="px-2 pb-4" />
          <ThreadList />
        </div>
      </div>
      <div className="hidden h-full md:block">
        {hasBots ? (
          <HomeDashboard />
        ) : loading ? (
          <PageSkeleton label="Loading your team" />
        ) : (
          <div className="flex h-full items-center justify-center">
            <NoChatsYet />
          </div>
        )}
      </div>
    </>
  );
}

/** Bigger screens, before your organization has any bots. */
function NoChatsYet() {
  return (
    <Empty className="text-foreground">
      <EmptyHeader>
        <EmptyTitle>Your team has no bots yet</EmptyTitle>
        <EmptyDescription>Create one with its own job and limits, or hire a ready-made one from the marketplace.</EmptyDescription>
      </EmptyHeader>
      <EmptyContent className="flex-row justify-center">
        <Button asChild><Link href="/bots/new">Create a bot</Link></Button>
        <Button asChild variant="outline"><Link href="/marketplace">Browse marketplace</Link></Button>
      </EmptyContent>
    </Empty>
  );
}
