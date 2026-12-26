import { useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { actions, useBotLessons } from "@/data/store";
import type { ID } from "@/data/types";

interface MakeRoomProps {
  botId: ID;
  botName: string;
  sending: boolean;
  onDrop: (lessonIds: ID[]) => void;
  onBack: () => void;
}

/** The bot holds as many lessons as it can work by: you choose which one it forgets for the new one. */
export function MakeRoom({ botId, botName, sending, onDrop, onBack }: MakeRoomProps) {
  const id = useId();
  const load = useBotLessons(botId);
  const [chosen, setChosen] = useState<ID[]>([]);
  const heading = useRef<HTMLParagraphElement>(null);
  const kept = load?.page?.kept.filter((lesson) => lesson.canChange);

  useEffect(() => {
    void actions.loadBotLessons(botId);
    heading.current?.focus();
  }, [botId]);

  const choose = (lessonId: ID, on: boolean) => setChosen((ids) => (on ? [...ids, lessonId] : ids.filter((each) => each !== lessonId)));

  return (
    <div role="group" aria-labelledby={id} className="mt-3 border-t pt-3">
      <p id={id} ref={heading} tabIndex={-1} className="rounded-sm text-[13px] text-pretty outline-none focus-visible:ring-2 focus-visible:ring-ring/50">
        {botName} has no room for another lesson. What can it forget?
      </p>
      {load?.error && !kept && <p role="alert" className="mt-2 text-xs text-destructive">{load.error}</p>}
      {!kept && !load?.error && <Skeleton className="mt-2 h-24 rounded-xl" aria-label="Loading what it was taught" />}
      {kept?.length === 0 && <p className="mt-2 text-xs text-pretty text-muted-foreground">Everything it holds was taught for everyone. Only somebody who may change its instructions can make room.</p>}
      {kept && kept.length > 0 && (
        <ul className="mt-2 max-h-64 divide-y overflow-y-auto rounded-xl border">
          {kept.map((lesson) => (
            <li key={lesson.id}>
              <label className="flex min-h-11 cursor-pointer items-start gap-3 p-3 text-[13px] has-focus-visible:bg-muted/60">
                <Checkbox className="mt-0.5" checked={chosen.includes(lesson.id)} onCheckedChange={(on) => choose(lesson.id, on === true)} disabled={sending} />
                <span className="min-w-0 text-pretty wrap-anywhere">{lesson.text}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" className="max-sm:h-11" disabled={sending || chosen.length === 0} onClick={() => onDrop(chosen)}>
          {sending && <Spinner />} {chosen.length > 1 ? `Forget ${chosen.length} and remember this` : "Forget it and remember this"}
        </Button>
        <Button size="sm" variant="ghost" className="max-sm:h-11" disabled={sending} onClick={onBack}>Back</Button>
      </div>
    </div>
  );
}
