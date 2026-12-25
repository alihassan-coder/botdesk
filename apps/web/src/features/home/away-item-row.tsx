import Link from "next/link";
import { CalendarClock } from "lucide-react";
import { ClockTime, TimeAgo } from "@/components/time-ago";
import { Button } from "@/components/ui/button";
import { useBot, useBots } from "@/data/store";
import type { AwayItem } from "@/data/types";
import { BotAvatar } from "@/features/bots/bot-avatar";
import { routineLink } from "@/lib/away";
import { cn } from "@/lib/utils";
import { AwayProof } from "./away-proof";

/** One finished job: who did it, what it was (opens the chat), why it failed if it did, and what its tools really did. */
export function AwayItemRow({ item }: { item: AwayItem }) {
  const bot = useBot(item.botId);
  const helpers = useBots().filter((b) => item.helperBotIds.includes(b.id));
  const byWhom = [bot?.name ?? "A bot that was removed", ...helpers.map((b) => b.name)];

  return (
    <li className="flex items-start gap-3">
      <span className="mt-0.5 shrink-0">
        {bot ? <BotAvatar name={bot.name} color={bot.avatarColor} size="sm" /> : <CalendarClock className="size-6 text-muted-foreground" aria-hidden />}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex items-baseline gap-3">
          <Title item={item} />
          <When iso={item.at} />
        </div>
        <p className="text-xs text-muted-foreground">
          {byWhom.length > 1 ? `${byWhom.slice(0, -1).join(", ")} with ${byWhom.at(-1)}` : byWhom[0]}
          {item.source === "routine" && ", on a routine"}
          {item.source === "trigger" && ", on a trigger"}
          {item.source === "follow-up" && ", on a follow-up"}
        </p>
        {item.reason && (
          <p className="text-sm wrap-anywhere">
            {item.outcome === "skipped" ? `Didn't start${item.times > 1 ? ` ${item.times} times` : ""}: ` : ""}
            {item.reason}
          </p>
        )}
        <AwayProof item={item} />
        {item.repeat && (
          <Button asChild variant="outline" size="xs" className="mt-0.5 w-fit">
            <Link href={routineLink(item.repeat)}><CalendarClock /> Make this a routine</Link>
          </Button>
        )}
      </div>
    </li>
  );
}

const TITLE = "line-clamp-2 min-w-0 flex-1 text-sm font-medium wrap-anywhere";

/** A routine that didn't start has no chat to open: it opens your routines. */
function Title({ item }: { item: AwayItem }) {
  const href = item.outcome === "skipped" ? "/routines" : item.threadId ? `/chat/${item.threadId}` : null;
  if (!href) return <span className={TITLE}>{item.title}</span>;
  return <Link href={href} className={cn(TITLE, "underline-offset-4 hover:underline focus-visible:underline")}>{item.title}</Link>;
}

function When({ iso }: { iso: string }) {
  return (
    <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
      <TimeAgo iso={iso} />
      <span className="sr-only">, <ClockTime iso={iso} /></span>
    </span>
  );
}
