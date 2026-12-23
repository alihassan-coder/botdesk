import { useState } from "react";
import { Play } from "lucide-react";
import { toast } from "sonner";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useBot, useChatMovedOn, useIsRunGoing, useThread, useWhoseRun } from "@/data/store";
import type { Message } from "@/data/types";

const LIMIT = /reached its (?:time )?limit/i;
export const CONTINUE = "Continue where you left off.";

/**
 * A reply whose run used all its steps or its time. Mostly the bot answered with what it had (`errorCode`);
 * one that broke off without an answer is also known by its words.
 */
export function stoppedAtLimit(message: Message): boolean {
  if (message.status === "streaming") return false;
  return message.errorCode === "limit" || (message.status === "error" && LIMIT.test(message.error ?? ""));
}

/**
 * Says the bot stopped at its limit, not because something broke, and offers to carry on: Continue
 * picks the run up where it stopped, every step it took still in mind. When it can't (the chat moved on,
 * a reply from before a reload, the demo) it sends "Continue where you left off." (to the bot by name
 * in a group), which starts a fresh run that reads the chat so far. Once the chat has moved on, a quiet line.
 * The run works with the rights of the person who asked, so only they get the button. Nobody does once something
 * it did was undone: its saved work still says that was done, so the bot has to be told what to do now.
 * Nothing while the run is going on already (Continue was pressed before a reload).
 */
export function LimitStopNotice({ message }: { message: Message }) {
  const bot = useBot(message.author.type === "bot" ? message.author.id : undefined);
  const thread = useThread(message.threadId);
  const movedOn = useChatMovedOn(message);
  const goingOn = useIsRunGoing(message.stoppedRunId);
  const whose = useWhoseRun(message);
  const [busy, setBusy] = useState(false);
  const text = thread?.kind === "group" && bot ? `@${bot.handle} ${CONTINUE}` : CONTINUE;

  // One press at a time: where Continue sends a message, a second press would send it twice.
  async function goOn() {
    setBusy(true);
    const result = await actions.continueStopped(message, text);
    setBusy(false);
    if (!result.ok) toast.error(result.error);
  }

  if (goingOn) return null;
  if (movedOn) return <p className="text-xs text-muted-foreground">Stopped at its limit</p>;
  return (
    <Alert role="status" className="max-w-[560px]">
      <Play />
      <AlertTitle>{bot ? `${bot.name} stopped at its limit` : "Stopped at its limit"}</AlertTitle>
      <AlertDescription>
        <p>{message.error} Nothing went wrong: a run gets a set number of steps and minutes, and this job needed more.</p>
        <div className="mt-2">
          {message.cantContinue ? <p>{message.cantContinue}</p> : whose ? <p>{whose} asked for this, so only they can continue it.</p> : (
            <Button size="sm" disabled={busy} onClick={() => void goOn()}>
              {busy && <Spinner />} Continue
            </Button>
          )}
        </div>
      </AlertDescription>
    </Alert>
  );
}
