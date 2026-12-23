import Link from "next/link";
import { TimeAgo } from "@/components/time-ago";
import { useBot, useThread } from "@/data/store";
import type { Approval } from "@/data/types";
import { BotAvatar } from "@/features/bots/bot-avatar";
import { ApprovalCard } from "./approval-card";

/** One request: which bot asked, in which chat, when; then the card itself. */
export function ApprovalEntry({ approval }: { approval: Approval }) {
  const bot = useBot(approval.botId);
  const thread = useThread(approval.threadId);

  return (
    <article className="flex max-w-[560px] flex-col gap-2" aria-label={approval.title}>
      <div className="flex items-center gap-2 text-sm">
        {bot && <BotAvatar name={bot.name} color={bot.avatarColor} size="sm" />}
        <span className="font-medium">{bot?.name ?? "A removed bot"}</span>
        {thread && (
          <>
            <span className="text-muted-foreground">in</span>
            <Link href={`/chat/${approval.threadId}`} className="-my-2 truncate py-2 text-muted-foreground underline-offset-4 hover:text-foreground hover:underline">
              {thread.kind === "dm" ? "your chat" : thread.title}
            </Link>
          </>
        )}
        <TimeAgo iso={approval.requestedAt} className="ml-auto shrink-0 text-xs text-muted-foreground" />
      </div>
      <ApprovalCard approvalId={approval.id} />
    </article>
  );
}
