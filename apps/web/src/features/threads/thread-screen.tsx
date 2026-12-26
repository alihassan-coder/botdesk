"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { useIsMobile } from "@/hooks/use-mobile";
import { useStoredState } from "@/hooks/use-stored-state";
import { ChatSkeleton } from "@/components/page-skeletons";
import { actions, useBotsLoading, useThread } from "@/data/store";
import { Composer } from "./composer";
import { DetailsContent, DetailsPane } from "./details-pane";
import { MessageList } from "./message-list";
import { ThreadHeader } from "./thread-header";

const DESKTOP = "(min-width: 1280px)";

/**
 * A conversation: header, messages, composer, and the details pane.
 * Desktop shows details beside the chat; smaller screens open them in a sheet.
 */
export function ThreadScreen({ threadId }: { threadId: string }) {
  const thread = useThread(threadId);
  const chatsLoading = useBotsLoading();
  const isPhone = useIsMobile();
  const [paneOpen, setPaneOpen] = useStoredState("botdesk.detailsPane.open", true);
  const [paneWidth, setPaneWidth] = useStoredState("botdesk.detailsPane.width", 340);
  const [sheetOpen, setSheetOpen] = useState(false);

  // Looking at a chat means you've read it: now, when you come back to the tab, and as messages arrive.
  useEffect(() => actions.viewThread(threadId), [threadId]);

  // Load its messages and follow new ones while it's open (on the API; the mock has them already).
  // Waits for the chat list, so a reload straight into a chat works too.
  const found = thread !== undefined;
  useEffect(() => (found ? actions.openThread(threadId) : undefined), [threadId, found]);

  // The same skeleton as the route's fallback, with the details pane as this browser keeps it.
  if (!thread && chatsLoading) return <ChatSkeleton paneOpen={paneOpen} paneWidth={paneWidth} />;
  if (!thread) return <ThreadNotFound />;

  function toggleDetails() {
    if (window.matchMedia(DESKTOP).matches) setPaneOpen(!paneOpen);
    else setSheetOpen(true);
  }

  return (
    <div className="flex h-full min-h-0">
      <div className="flex min-w-0 flex-1 flex-col">
        <ThreadHeader thread={thread} onToggleDetails={toggleDetails} />
        <MessageList thread={thread} />
        {/* A fresh composer per chat: files attached here were uploaded to this chat's bot (or shared). */}
        <Composer key={thread.id} thread={thread} />
      </div>

      {paneOpen && <DetailsPane thread={thread} width={paneWidth} onResize={setPaneWidth} />}

      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        {/* The tab bar leaves room for the sheet's close button. The height is set on the side, or the sheet's own
            "as tall as it needs" wins and a long panel's tabs end up above the screen. */}
        <SheetContent
          side={isPhone ? "bottom" : "right"}
          // The sheet hears Escape before the box you're typing in. One that uses it itself says so.
          onEscapeKeyDown={(event) => event.target instanceof Element && event.target.closest("[data-keeps-escape]") && event.preventDefault()}
          className={`p-0 [&_[data-slot=tabs-list]]:mr-12 ${isPhone ? "data-[side=bottom]:h-[85svh] rounded-t-2xl" : "w-[360px]"}`}
        >
          <SheetTitle className="sr-only">Details for {thread.title}</SheetTitle>
          <DetailsContent thread={thread} />
        </SheetContent>
      </Sheet>
    </div>
  );
}

function ThreadNotFound() {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-2 p-8 text-center">
      <h1 className="text-lg font-semibold">This chat doesn&apos;t exist</h1>
      <p className="text-sm text-muted-foreground">It may have been deleted, or the link is wrong.</p>
      <Link href="/home" className="mt-2 text-sm font-medium text-brand hover:underline">
        Back to your bots
      </Link>
    </div>
  );
}
