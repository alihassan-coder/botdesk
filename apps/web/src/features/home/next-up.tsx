import Link from "next/link";
import { useBots } from "@/data/store";
import type { AwayReport } from "@/data/types";
import { useNow } from "@/hooks/use-now";
import { formatClockTime } from "@/lib/format";
import { AwayGroup } from "./away-group";

/** The routines still to come today, on your clock. */
export function NextUp({ items }: { items: AwayReport["nextUp"] }) {
  const bots = useBots();
  const now = useNow();
  return (
    <AwayGroup title="Next up today" total={items.length}>
      {items.map((next) => (
        <li key={next.routineId} className="flex items-baseline gap-3 text-sm">
          <time dateTime={next.at} className="w-16 shrink-0 text-muted-foreground tabular-nums">{now === null ? "" : formatClockTime(next.at)}</time>
          <span className="min-w-0 truncate">
            <Link href="/routines" className="font-medium underline-offset-4 hover:underline">{next.name}</Link>
            <span className="text-muted-foreground"> by {bots.find((b) => b.id === next.botId)?.name ?? "a bot"}</span>
          </span>
        </li>
      ))}
    </AwayGroup>
  );
}
