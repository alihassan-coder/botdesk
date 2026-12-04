import { useBot } from "@/data/store";
import type { Message, Thread } from "@/data/types";

/** A message sent with /new: a fresh start, shown as a divider rather than a bubble. */
export function isFreshStart(message: Message): boolean {
  // One the API refused ("Not sent") stays a bubble, so its error shows.
  return message.author.type === "user" && message.status !== "error" && message.parts.some((p) => p.type === "slash-command" && p.name === "new");
}

/**
 * Where someone sent /new (a new conversation): bots read only the messages below it. Nothing above
 * is deleted, and memories stay, so the line says both. Looks like the day divider: quiet and centred.
 */
export function FreshStartDivider({ thread }: { thread: Thread }) {
  const bot = useBot(thread.kind === "dm" ? thread.botId : undefined);
  const note =
    thread.kind === "dm"
      ? `${bot?.name ?? thread.title} won't read the messages above. What it remembers stays.`
      : "Bots won't read the messages above. What they remember stays.";
  return (
    <div className="flex flex-col items-center gap-1.5 text-center">
      <div className="flex w-full items-center gap-3">
        <span aria-hidden="true" className="h-px flex-1 bg-border" />
        <p className="rounded-full bg-muted px-3 py-1 text-xs font-medium text-muted-foreground">New conversation</p>
        <span aria-hidden="true" className="h-px flex-1 bg-border" />
      </div>
      <p className="max-w-md text-xs text-muted-foreground">{note}</p>
    </div>
  );
}
