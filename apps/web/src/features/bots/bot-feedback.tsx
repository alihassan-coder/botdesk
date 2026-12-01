import { useEffect, useState } from "react";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { TimeAgo } from "@/components/time-ago";
import { actions } from "@/data/store";
import type { Bot, BotFeedback } from "@/data/types";

/** In a bot's details: how people rated its replies in the last 30 days, and (owners and admins) what they said. */
export function BotFeedbackSummary({ bot }: { bot: Bot }) {
  const [summary, setSummary] = useState<BotFeedback | null>(null);

  useEffect(() => {
    let current = true;
    void actions.loadBotFeedback(bot.id).then((result) => {
      if (current && result.ok) setSummary(result.feedback);
    });
    return () => {
      current = false;
    };
  }, [bot.id]);

  if (!summary) return null;
  const rated = summary.up + summary.down;
  return (
    <section aria-labelledby={`feedback-${bot.id}`} className="flex flex-col gap-2">
      <h3 id={`feedback-${bot.id}`} className="text-xs font-medium text-muted-foreground">
        Feedback, last 30 days
      </h3>
      {rated === 0 ? (
        <p className="text-xs text-muted-foreground">No ratings yet. Rate a reply with the thumbs under it.</p>
      ) : (
        <p className="flex items-center gap-3 text-sm tabular-nums">
          <span className="flex items-center gap-1">
            <ThumbsUp className="size-3.5 text-success" aria-hidden />
            {summary.up}
            <span className="sr-only">good</span>
          </span>
          <span className="flex items-center gap-1">
            <ThumbsDown className="size-3.5 text-destructive" aria-hidden />
            {summary.down}
            <span className="sr-only">bad</span>
          </span>
        </p>
      )}
      {summary.notes.length > 0 && (
        <ul className="flex flex-col gap-2">
          {summary.notes.map((note, i) => (
            <li key={`${note.messageId}-${i}`} className="rounded-lg border bg-muted/30 px-3 py-2 text-xs">
              <p className="text-pretty">
                {note.rating === "down" ? (
                  <ThumbsDown className="mr-1 inline size-3 text-destructive" aria-label="Bad reply:" />
                ) : (
                  <ThumbsUp className="mr-1 inline size-3 text-success" aria-label="Good reply:" />
                )}
                {note.note}
              </p>
              <p className="mt-1 text-muted-foreground">
                {note.by} · <TimeAgo iso={note.updatedAt} />
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
