import Link from "next/link";
import { CircleAlert, Square } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useBot, useWhoseRun } from "@/data/store";
import type { Message } from "@/data/types";
import { replyProblem, type WayOn } from "@/lib/reply-problem";
import { BudgetStopNotice } from "./budget-stop-notice";
import { ChangeModelDialog } from "./change-model-dialog";
import { LimitStopNotice, stoppedAtLimit } from "./limit-stop-notice";
import { TryAgainButton } from "./try-again-button";

/**
 * A reply that didn't finish: what happened, in plain words, and the button that gets the person going again.
 * `movedOn`: something was asked since, so it's only a quiet line where the reply would have been.
 */
export function ReplyProblemNotice({ message, movedOn = false }: { message: Message; movedOn?: boolean }) {
  const isBots = message.author.type === "bot";
  const bot = useBot(isBots ? message.author.id : undefined);
  const whose = useWhoseRun(message);

  if (!isBots) return <NotSent message={message} />;
  if (movedOn) return <p className="text-xs text-pretty text-muted-foreground">{message.errorCode === "stopped" ? STOPPED : `This reply didn't finish. ${message.error ?? ""}`}</p>;
  if (message.errorCode === "stopped") {
    return (
      <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <Square className="size-3 fill-current" aria-hidden /> {STOPPED}
        </span>
        <TryAgainButton message={message} variant="ghost" />
      </div>
    );
  }
  if (message.errorCode === "budget") return <BudgetStopNotice message={message} />;
  if (stoppedAtLimit(message)) return <LimitStopNotice message={message} />;

  const { title, ways } = replyProblem(message, bot?.name);
  // The best way on stands out; the others are there without competing.
  const variant = (way: WayOn) => (way === ways[0] ? "default" : "ghost");

  return (
    <Alert role="status" className="max-w-[560px]">
      <CircleAlert />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        {message.error && <p>{message.error}</p>}
        <div className="mt-2 flex flex-wrap gap-2">
          {ways.map((way) => {
            if (way === "try-again") return <TryAgainButton key={way} message={message} variant={variant(way)} />;
            if (way === "change-model") return bot && !whose ? <ChangeModelDialog key={way} bot={bot} message={message} variant={variant(way)} /> : null;
            const { href, label } = PLACES[way];
            return (
              <Button key={way} asChild size="sm" variant={variant(way)}>
                <Link href={href} className="no-underline!">{label}</Link>
              </Button>
            );
          })}
        </div>
      </AlertDescription>
    </Alert>
  );
}

const STOPPED = "Stopped before it finished.";

const PLACES: Record<Exclude<WayOn, "try-again" | "change-model">, { href: string; label: string }> = {
  "add-key": { href: "/settings/models", label: "Add a key" },
  "check-key": { href: "/settings/models", label: "Check the key" },
  "local-agents": { href: "/settings/local-agents", label: "Open Local agents" },
};

/** Your own message that never left this browser. */
function NotSent({ message }: { message: Message }) {
  return (
    <div role="status" className="flex max-w-[560px] flex-wrap items-center justify-end gap-x-2 gap-y-1 text-right text-xs">
      <span className="text-pretty text-destructive">{message.error ?? "Not sent."}</span>
      <TryAgainButton message={message} label="Send again" variant="outline" />
    </div>
  );
}
