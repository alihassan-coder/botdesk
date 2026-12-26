import { useEffect, useRef, useState } from "react";
import { GraduationCap } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useBot, useCurrentUser, useUser, type LessonResult } from "@/data/store";
import type { Lesson, LessonAnswer } from "@/data/types";
import { PartCard } from "@/features/messages/part-card";
import { lessonOutcome, personName } from "@/lib/lesson-text";
import { LessonQuestion } from "./lesson-question";
import { MakeRoom } from "./make-room";

type Remember = Extract<LessonAnswer, { answer: "remember" }>;

/**
 * A bot asks whether to always do it the way you just corrected it (ADR 0062). You read the exact sentence it
 * would keep, and say yes, change it, or keep nothing. Nothing is learned until then, and your answer can be taken
 * back right here.
 *
 * Only the person who corrected the bot is asked; the others in a group read what became of it. When the bot has no
 * room, the same card asks what may make way. Answering moves focus to the line that says what happens now.
 */
export function LessonCard({ lesson }: { lesson: Lesson }) {
  const me = useCurrentUser().id;
  const botName = useBot(lesson.botId)?.name ?? "This bot";
  const taughtBy = personName(lesson.taughtBy, me, useUser(lesson.taughtBy)?.name);
  const changedBy = personName(lesson.changedBy, me, useUser(lesson.changedBy)?.name);
  const [sending, setSending] = useState<"yes" | "no" | null>(null);
  /** The yes the bot had no room for, until something makes way. */
  const [refused, setRefused] = useState<Remember>();
  const line = useRef<HTMLParagraphElement>(null);
  const changedHere = useRef(false);
  const isAsking = lesson.status === "suggested" && lesson.canAnswer;

  useEffect(() => {
    // The button you used is gone: carry on from the line that took its place.
    if (!changedHere.current || lesson.status === "suggested") return;
    changedHere.current = false;
    line.current?.focus();
  }, [lesson.status]);

  async function change(how: "yes" | "no", action: () => Promise<LessonResult>) {
    setSending(how);
    changedHere.current = true;
    const result = await action();
    setSending(null);
    if (!result.ok) changedHere.current = false;
    return result;
  }

  async function answer(said: LessonAnswer) {
    const result = await change(said.answer === "remember" ? "yes" : "no", () => actions.answerLesson(lesson.id, said));
    if (result.ok) setRefused(undefined);
    else if (result.isFull && said.answer === "remember" && !said.drop) setRefused(said);
    else toast.error(result.error);
  }

  async function takeBack() {
    const result = await change("no", () => actions.removeLesson(lesson.id));
    if (!result.ok) toast.error(result.error);
  }

  return (
    <PartCard role="group" aria-label={`Lesson: ${lesson.text || botName}`} className={isAsking ? "border-brand/40 ring-4 ring-brand/5" : undefined}>
      <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-brand">
        <GraduationCap className="size-3.5 shrink-0" aria-hidden /> {isAsking ? `${botName} asks` : `Lesson for ${botName}`}
      </p>
      {isAsking && <LessonQuestion lesson={lesson} botName={botName} taughtBy={taughtBy} sending={sending} isFull={refused !== undefined} onAnswer={(said) => void answer(said)} />}
      {!isAsking && lesson.text && <p className="text-pretty wrap-anywhere">“{lesson.text}”</p>}
      {/* Always mounted, so what became of it is announced. */}
      <div aria-live="polite">
        {!isAsking && (
          <p ref={line} tabIndex={-1} className="mt-1 rounded-sm text-[13px] text-pretty text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/50">
            {lessonOutcome(lesson, botName, { taughtBy, changedBy })}
          </p>
        )}
      </div>
      {refused ? (
        <MakeRoom botId={lesson.botId} botName={botName} sending={sending !== null} onDrop={(drop) => void answer({ ...refused, drop })} onBack={() => setRefused(undefined)} />
      ) : (
        !isAsking && <SecondThoughts lesson={lesson} busy={sending !== null} onTakeBack={() => void takeBack()} onRemember={() => void answer({ answer: "remember" })} />
      )}
    </PartCard>
  );
}

/** Every answer can be taken back: a yes, a "just this once", and a removal. */
function SecondThoughts({ lesson, busy, onTakeBack, onRemember }: { lesson: Lesson; busy: boolean; onTakeBack: () => void; onRemember: () => void }) {
  const { status, canAnswer, canChange } = lesson;
  const [label, onPress] =
    status === "kept" && canChange ? (["Take it back", onTakeBack] as const)
    : status === "declined" && canAnswer ? (["Remember it after all", onRemember] as const)
    : (status === "removed" || status === "replaced") && canChange ? (["Put it back", onRemember] as const)
    : [];
  if (!label) return null;
  return (
    <Button size="sm" variant="outline" className="mt-2.5 max-sm:h-11" onClick={onPress} disabled={busy}>
      {busy && <Spinner />} {label}
    </Button>
  );
}
