import { useEffect, useRef, useState } from "react";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import type { KeptLesson, Lesson, LessonAnswer } from "@/data/types";
import { staysBeside, takesPlaceOf, whatHappened, yesTo } from "@/lib/lesson-text";
import { LessonScope } from "./lesson-scope";
import { LessonWords } from "./lesson-words";

interface LessonQuestionProps {
  lesson: Lesson;
  botName: string;
  taughtBy: string;
  sending: "yes" | "no" | null;
  /** The bot has no room: below, the card asks what makes way, so these buttons wait. */
  isFull: boolean;
  /** You came back to it: carry on from here. */
  takesFocus: boolean;
  onAnswer: (answer: LessonAnswer) => void;
}

/** The question itself: the sentence as the bot would keep it, whose chats it counts in, and your three answers. */
export function LessonQuestion({ lesson, botName, taughtBy, sending, isFull, takesFocus, onAnswer }: LessonQuestionProps) {
  const [draft, setDraft] = useState<string>();
  const [forEveryone, setForEveryone] = useState(lesson.forEveryone && lesson.canTeachEveryone);
  /** It only looks like the opposite of one that's kept: they say different things, so both count. */
  const [keepBoth, setKeepBoth] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const backToEdit = useRef(false);
  const isEditing = draft !== undefined;
  const words = draft?.trim();
  const busy = sending !== null;
  const rivals = takesPlaceOf(lesson, forEveryone);

  useEffect(() => {
    if (isEditing || !backToEdit.current) return;
    backToEdit.current = false;
    editButton.current?.focus();
  }, [isEditing]);

  useEffect(() => {
    if (takesFocus) heading.current?.focus();
  }, [takesFocus]);

  function cancelEdit() {
    backToEdit.current = true;
    setDraft(undefined);
  }

  return (
    <>
      <h3 ref={heading} tabIndex={-1} className="rounded-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/50">Should I always do it like this?</h3>
      {isEditing ? (
        <LessonWords value={draft} onChange={setDraft} onCancel={cancelEdit} disabled={busy || isFull} className="mt-2" />
      ) : (
        <blockquote className="mt-2 rounded-xl bg-muted/60 p-3 text-[15px] leading-snug text-pretty wrap-anywhere">{lesson.text}</blockquote>
      )}
      <p className="mt-2 text-xs text-muted-foreground">{whatHappened(lesson, taughtBy)}</p>
      <div aria-live="polite">
        {rivals.map((each) => <Beside key={each.id} lesson={each} before={keepBoth ? "This one stays too:" : "It takes the place of:"} isGone={!keepBoth} />)}
      </div>
      {rivals.length > 0 && (
        <Button size="xs" variant="outline" className="mt-2 max-sm:h-11 max-sm:px-3" disabled={busy || isFull} onClick={() => setKeepBoth(!keepBoth)}>
          {rivals.length > 1 ? (keepBoth ? "Replace them" : "Keep them all") : keepBoth ? "Replace it" : "Keep both"}
        </Button>
      )}
      {staysBeside(lesson, forEveryone).map((each) => <Beside key={each.id} lesson={each} before="Everyone taught it:" after="In your own chats, yours counts instead." />)}
      <LessonScope botName={botName} forEveryone={forEveryone} canTeachEveryone={lesson.canTeachEveryone} onChange={setForEveryone} disabled={busy || isFull} />
      {!isFull && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button size="sm" className="max-sm:h-11" disabled={busy || words === ""} onClick={() => onAnswer(yesTo(lesson, { text: words || lesson.text, forEveryone, keepBoth }))}>
            {sending === "yes" ? <Spinner /> : <Check />} Yes, remember
          </Button>
          {isEditing ? (
            <Button size="sm" variant="ghost" className="max-sm:h-11" disabled={busy} onClick={cancelEdit}>Cancel</Button>
          ) : (
            <>
              <Button ref={editButton} size="sm" variant="outline" className="max-sm:h-11" disabled={busy} onClick={() => setDraft(lesson.text)}>Edit</Button>
              <Button size="sm" variant="ghost" className="max-sm:h-11" disabled={busy} onClick={() => onAnswer({ answer: "just-once" })}>
                {sending === "no" && <Spinner />} Just this once
              </Button>
            </>
          )}
        </div>
      )}
    </>
  );
}

/** It says the opposite of one that's kept: both are here to read, so nobody loses one by surprise. */
function Beside({ lesson, before, after, isGone }: { lesson: KeptLesson; before: string; after?: string; isGone?: boolean }) {
  return (
    <p className="mt-3 border-l-2 border-foreground/15 pl-3 text-[13px] text-pretty wrap-anywhere text-muted-foreground">
      {before} <q className={isGone ? "line-through decoration-foreground/40" : undefined}>{lesson.text}</q> {after}
    </p>
  );
}
