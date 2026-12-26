import { useEffect, useRef, useState } from "react";
import { GraduationCap } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useBot, useCurrentUser, useUser, type LessonResult } from "@/data/store";
import type { ID, Lesson, LessonAnswer } from "@/data/types";
import { PartCard } from "@/features/messages/part-card";
import { lessonOutcome, personName, yesTo } from "@/lib/lesson-text";
import { LessonQuestion } from "./lesson-question";
import { MakeRoom } from "./make-room";
import { PutBack } from "./put-back";

type Remember = Extract<LessonAnswer, { answer: "remember" }>;

/**
 * A bot asks whether to always do it the way you just corrected it (ADR 0062). You read the exact sentence it
 * would keep, and say yes, change it, or keep nothing. Nothing is learned until then, and your answer can be taken
 * back right here.
 *
 * Only the person who corrected the bot is asked; the others in a group read what became of it. When the bot has no
 * room, the same card asks what may make way. Answering moves focus to the line that says what happens now, and
 * changing your mind asks the whole question again: for whom, and what it takes the place of, may have changed.
 */
export function LessonCard({ lesson, threadId }: { lesson: Lesson; threadId: ID }) {
  const me = useCurrentUser().id;
  const botName = useBot(lesson.botId)?.name ?? "This bot";
  const taughtBy = personName(lesson.taughtBy, me, useUser(lesson.taughtBy)?.name);
  const changedBy = personName(lesson.changedBy, me, useUser(lesson.changedBy)?.name);
  const [sending, setSending] = useState<"yes" | "no" | null>(null);
  /** The yes the bot had no room for, until something makes way. */
  const [refused, setRefused] = useState<Remember>();
  const line = useRef<HTMLParagraphElement>(null);
  const changedHere = useRef(false);
  /** You said "just this once", and want to answer again. */
  const [askedAgain, setAskedAgain] = useState(false);
  const isAsking = lesson.canAnswer && (lesson.status === "suggested" || (lesson.status === "declined" && askedAgain));

  useEffect(() => {
    // The button you used is gone: carry on from the line that took its place.
    if (!changedHere.current || isAsking) return;
    changedHere.current = false;
    line.current?.focus();
  }, [lesson.status, isAsking]);

  async function change(how: "yes" | "no", action: () => Promise<LessonResult>) {
    setSending(how);
    changedHere.current = true;
    const result = await action();
    setSending(null);
    if (!result.ok) changedHere.current = false;
    return result;
  }

  async function answer(said: LessonAnswer) {
    if (said.answer === "just-once" && lesson.status === "declined") {
      changedHere.current = true;
      return setAskedAgain(false); // as it was
    }
    const result = await change(said.answer === "remember" ? "yes" : "no", () => actions.answerLesson(lesson.id, said, threadId));
    if (result.ok) {
      setRefused(undefined);
      setAskedAgain(false);
    } else if (result.isFull && said.answer === "remember" && !said.drop) {
      setRefused(said);
    } else {
      setRefused(undefined); // what that yes was to may have changed: read it again
      toast.error(result.error);
    }
  }

  async function takeBack() {
    const result = await change("no", () => actions.removeLesson(lesson.id, threadId));
    if (!result.ok) toast.error(result.error);
  }

  return (
    <PartCard role="group" aria-label={`Lesson: ${lesson.text || botName}`} className={isAsking ? "border-brand/40 ring-4 ring-brand/5" : undefined}>
      <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-brand">
        <GraduationCap className="size-3.5 shrink-0" aria-hidden /> {isAsking ? `${botName} asks` : `Lesson for ${botName}`}
      </p>
      {isAsking && <LessonQuestion lesson={lesson} botName={botName} taughtBy={taughtBy} sending={sending} isFull={refused !== undefined} takesFocus={askedAgain} onAnswer={(said) => void answer(said)} />}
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
        <MakeRoom botId={lesson.botId} botName={botName} forEveryone={refused.forEveryone} sending={sending !== null} onDrop={(drop) => void answer({ ...refused, drop })} onBack={() => setRefused(undefined)} />
      ) : (
        !isAsking && <SecondThoughts lesson={lesson} busy={sending !== null} onTakeBack={() => void takeBack()} onAskAgain={() => setAskedAgain(true)} onPutBack={() => void answer(yesTo(lesson))} />
      )}
    </PartCard>
  );
}

interface SecondThoughtsProps {
  lesson: Lesson;
  busy: boolean;
  onTakeBack: () => void;
  onAskAgain: () => void;
  onPutBack: () => void;
}

/** Every answer can be taken back: a yes, a "just this once", and a removal. */
function SecondThoughts({ lesson, busy, onTakeBack, onAskAgain, onPutBack }: SecondThoughtsProps) {
  const { status, canAnswer, canChange, forEveryone } = lesson;
  if ((status === "removed" || status === "replaced") && canChange) {
    return <PutBack lesson={lesson} label={forEveryone ? "Put it back for everyone" : "Put it back"} busy={busy} onPutBack={onPutBack} className="mt-2.5" />;
  }
  const [label, onPress] =
    status === "kept" && canChange ? (["Take it back", onTakeBack] as const)
    : status === "declined" && canAnswer ? (["Change my answer", onAskAgain] as const)
    : [];
  if (!label) return null;
  return (
    <Button size="sm" variant="outline" className="mt-2.5 max-sm:h-11" onClick={onPress} disabled={busy}>
      {busy && <Spinner />} {label}
    </Button>
  );
}
