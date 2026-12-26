import { useEffect, useId, useRef } from "react";
import { ChevronDown } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { actions, useBotLessons } from "@/data/store";
import type { Bot, Lesson } from "@/data/types";
import { correctionsLine, roomLines } from "@/lib/lesson-text";
import { GoneRow, LessonRow } from "./lesson-row";

/**
 * What a bot was taught (ADR 0062), in its details: whether it helps, in two plain numbers; each sentence it works
 * by, for everyone and for you, with who taught it; and what was removed lately, while it can be put back.
 */
export function BotLessons({ bot }: { bot: Bot }) {
  const load = useBotLessons(bot.id);
  const headingId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => void actions.loadBotLessons(bot.id), [bot.id]);
  const page = load?.page;
  const corrections = page && correctionsLine(page);

  return (
    <section aria-labelledby={headingId} aria-busy={load?.loading} className="flex flex-col gap-2 text-sm">
      <h3 id={headingId} ref={heading} tabIndex={-1} className="rounded-sm text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/50">What it was taught</h3>
      {load?.error && !page && <p role="alert" className="text-xs text-destructive">{load.error}</p>}
      {corrections && (
        <div>
          <p className="text-pretty tabular-nums">{corrections}</p>
          <p className="mt-0.5 text-xs text-pretty text-muted-foreground">Corrected means somebody changed it, said no, or undid it.</p>
        </div>
      )}
      {page && page.kept.length === 0 && (
        <p className="text-pretty text-muted-foreground">Nothing yet. Change, refuse or undo something it did, and it asks whether to always do it like that.</p>
      )}
      {page && page.kept.length > 0 && (
        <ul aria-labelledby={headingId} className="divide-y overflow-hidden rounded-xl border">
          {page.kept.map((lesson) => <LessonRow key={lesson.id} lesson={lesson} onRemoved={() => heading.current?.focus()} />)}
        </ul>
      )}
      {page && roomLines(page.room).map((line) => <p key={line} className="text-xs text-pretty text-muted-foreground">{line}</p>)}
      {page && page.gone.length > 0 && <Gone lessons={page.gone} />}
    </section>
  );
}

function Gone({ lessons }: { lessons: Lesson[] }) {
  return (
    <Collapsible className="group/gone">
      <CollapsibleTrigger className="tap-target flex items-center gap-1 rounded-md text-xs font-medium text-muted-foreground hover:text-foreground">
        <ChevronDown aria-hidden className="size-3.5 transition-transform duration-200 ease-out group-data-[state=open]/gone:rotate-180 motion-reduce:transition-none" />
        Removed lately ({lessons.length})
      </CollapsibleTrigger>
      <CollapsibleContent>
        <ul aria-label="Removed lately" className="mt-2 divide-y overflow-hidden rounded-xl border">
          {lessons.map((lesson) => <GoneRow key={lesson.id} lesson={lesson} />)}
        </ul>
      </CollapsibleContent>
    </Collapsible>
  );
}
