import { Suspense } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import Link from "next/link";
import { useBotsLoading, useThreads } from "@/data/store";
import type { Thread } from "@/data/types";
import { SidebarSection } from "./sidebar-section";
import { ThreadRow } from "./thread-row";

/**
 * All conversations, in sections: Pinned, Bots (your DMs), Groups, and what you began in Slack. Each folds with a click
 * on its header, like VS Code's side bar; a search shows every section. Used by the sidebar and
 * by the phone home screen.
 *
 * Rows highlight the open chat using the URL, which Next.js only knows at request
 * time, so the list sits in <Suspense>: the page prerenders with a skeleton and the
 * real list appears straight away in the browser.
 */
export function ThreadList({ query = "", onNavigate }: { query?: string; onNavigate?: () => void }) {
  return (
    <Suspense fallback={<ThreadListSkeleton />}>
      <ThreadSections query={query} onNavigate={onNavigate} />
    </Suspense>
  );
}

function ThreadSections({ query, onNavigate }: { query: string; onNavigate?: () => void }) {
  const threads = useThreads();
  const loading = useBotsLoading();
  const searching = query.trim() !== "";
  const matches = threads.filter((t) => t.title.toLowerCase().includes(query.trim().toLowerCase()));

  if (loading && threads.length === 0) return <ThreadListSkeleton />;
  if (threads.length === 0) return <NoBotsYet onNavigate={onNavigate} />;
  if (matches.length === 0) {
    return <p className="px-3 py-6 text-center text-sm text-muted-foreground">No bots or groups match “{query}”.</p>;
  }

  return (
    <div className="flex flex-col gap-3">
      <Section id="pinned" title="Pinned" threads={matches.filter((t) => t.pinned)} searching={searching} onNavigate={onNavigate} />
      <Section id="bots" title="Bots" threads={matches.filter((t) => !t.pinned && t.kind === "dm" && !t.beganIn)} searching={searching} onNavigate={onNavigate} />
      <Section id="groups" title="Groups" threads={matches.filter((t) => !t.pinned && t.kind === "group")} searching={searching} onNavigate={onNavigate} />
      <Section id="slack" title="From Slack" threads={matches.filter((t) => !t.pinned && t.beganIn === "slack")} searching={searching} onNavigate={onNavigate} />
    </div>
  );
}

function Section({
  id,
  title,
  threads,
  searching,
  onNavigate,
}: {
  id: string;
  title: string;
  threads: Thread[];
  searching: boolean;
  onNavigate?: () => void;
}) {
  if (threads.length === 0) return null;
  return (
    <SidebarSection id={id} title={title} count={threads.length} forceOpen={searching}>
      <ul className="flex flex-col gap-0.5 pt-0.5">
        {threads.map((thread) => (
          <li key={thread.id}>
            <ThreadRow thread={thread} onNavigate={onNavigate} />
          </li>
        ))}
      </ul>
    </SidebarSection>
  );
}

/** A new organization starts with no bots: say how to get one. */
function NoBotsYet({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <div className="flex flex-col gap-1 px-3 py-6 text-center text-sm group-data-[collapsible=icon]:hidden">
      <p className="font-medium">No bots yet</p>
      <p className="text-muted-foreground">
        <Link href="/bots/new" onClick={onNavigate} className="font-medium text-brand hover:underline">Create a bot</Link>
        {" or "}
        <Link href="/marketplace" onClick={onNavigate} className="font-medium text-brand hover:underline">hire one</Link>
        {" to get started."}
      </p>
    </div>
  );
}

function ThreadListSkeleton() {
  return (
    <div className="flex flex-col gap-1 px-2 pt-6" aria-hidden>
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="flex items-center gap-3 py-2">
          <Skeleton className="size-9 rounded-[10px]" />
          <div className="flex flex-1 flex-col gap-1.5">
            <Skeleton className="h-3 w-24" />
            <Skeleton className="h-2.5 w-40" />
          </div>
        </div>
      ))}
    </div>
  );
}
