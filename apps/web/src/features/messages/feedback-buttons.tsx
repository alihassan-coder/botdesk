import { useEffect, useId, useRef, useState } from "react";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover";
import { Textarea } from "@/components/ui/textarea";
import { actions, useReplyFeedback } from "@/data/store";
import type { Message } from "@/data/types";
import { cn } from "@/lib/utils";

/**
 * Under a bot's reply: was it good? Thumbs up, or thumbs down and (if you like) what went wrong.
 * Pressing the one you chose again takes it back. The bot's details count them; owners and admins read the notes.
 */
export function FeedbackButtons({ message }: { message: Message }) {
  const mine = useReplyFeedback(message.id);
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const noteId = useId();
  const badButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    void actions.loadFeedback(message.threadId);
  }, [message.threadId]);

  async function rate(rating: "up" | "down", withNote?: string) {
    const result =
      mine?.rating === rating && withNote === undefined
        ? await actions.takeBackFeedback(message)
        : await actions.giveFeedback(message, rating, withNote);
    if (!result.ok) toast.error(result.error);
  }

  return (
    <Popover open={asking} onOpenChange={setAsking}>
      <PopoverAnchor asChild>
        {/* `data-feedback-open` keeps the reply's actions shown while the note is open (see MessageActions). */}
        <span className="flex items-center gap-0.5" data-feedback-open={asking || undefined}>
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label="Good reply"
            aria-pressed={mine?.rating === "up"}
            className={cn("tap-target text-muted-foreground hover:text-foreground", mine?.rating === "up" && "text-foreground")}
            onClick={() => void rate("up")}
          >
            <ThumbsUp className={cn(mine?.rating === "up" && "fill-current")} />
          </Button>
          <Button
            ref={badButton}
            variant="ghost"
            size="icon-xs"
            aria-label="Bad reply"
            aria-pressed={mine?.rating === "down"}
            className={cn("tap-target text-muted-foreground hover:text-foreground", mine?.rating === "down" && "text-foreground")}
            onClick={() => {
              const takingBack = mine?.rating === "down";
              void rate("down");
              if (!takingBack) {
                setNote("");
                setAsking(true);
              }
            }}
          >
            <ThumbsDown className={cn(mine?.rating === "down" && "fill-current")} />
          </Button>
        </span>
      </PopoverAnchor>
      <PopoverContent
        align="start"
        className="w-72"
        onCloseAutoFocus={(event) => {
          event.preventDefault(); // back to the button it opened from, not the page
          badButton.current?.focus();
        }}
      >
        <form
          className="flex flex-col gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            void rate("down", note.trim());
            setAsking(false);
          }}
        >
          <label htmlFor={noteId} className="text-sm font-medium">
            What went wrong? <span className="font-normal text-muted-foreground">(optional)</span>
          </label>
          <Textarea id={noteId} value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={1000} autoFocus />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" size="sm" onClick={() => setAsking(false)}>
              Skip
            </Button>
            <Button type="submit" size="sm" disabled={!note.trim()}>
              Send
            </Button>
          </div>
        </form>
      </PopoverContent>
    </Popover>
  );
}
