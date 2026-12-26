import { useEffect, useRef, useState } from "react";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import type { Lesson, LessonAnswer } from "@/data/types";
import { whatHappened, whatItReplaces } from "@/lib/lesson-text";
import { LessonScope } from "./lesson-scope";
import { LessonWords } from "./lesson-words";

interface LessonQuestionProps {
  lesson: Lesson;
  botName: string;
  taughtBy: string;
  sending: "yes" | "no" | null;
  /** The bot has no room: below, the card asks what makes way, so these buttons wait. */
  isFull: boolean;
  onAnswer: (answer: LessonAnswer) => void;
}

/** The question itself: the sentence as the bot would keep it, whose chats it counts in, and your three answers. */
export function LessonQuestion({ lesson, botName, taughtBy, sending, isFull, onAnswer }: LessonQuestionProps) {
  const [draft, setDraft] = useState<string>();
  const [forEveryone, setForEveryone] = useState(lesson.forEveryone && lesson.canTeachEveryone);
  const editButton = useRef<HTMLButtonElement>(null);
  const backToEdit = useRef(false);
  const isEditing = draft !== undefined;
  const words = draft?.trim();
  const busy = sending !== null;

  useEffect(() => {
    if (isEditing || !backToEdit.current) return;
    backToEdit.current = false;
    editButton.current?.focus();
  }, [isEditing]);

  function cancelEdit() {
    backToEdit.current = true;
    setDraft(undefined);
  }

  return (
    <>
      <h3 className="font-medium">Should I always do it like this?</h3>
      {isEditing ? (
        <LessonWords value={draft} onChange={setDraft} onCancel={cancelEdit} disabled={busy || isFull} className="mt-2" />
      ) : (
        <blockquote className="mt-2 rounded-xl bg-muted/60 p-3 text-[15px] leading-snug text-pretty wrap-anywhere">{lesson.text}</blockquote>
      )}
      <p className="mt-2 text-xs text-muted-foreground">{whatHappened(lesson, taughtBy)}</p>
      {lesson.replaces && <Replaces replaces={lesson.replaces} forEveryone={forEveryone} />}
      <LessonScope botName={botName} forEveryone={forEveryone} canTeachEveryone={lesson.canTeachEveryone} onChange={setForEveryone} disabled={busy || isFull} />
      {!isFull && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button size="sm" className="max-sm:h-11" disabled={busy || words === ""} onClick={() => onAnswer({ answer: "remember", forEveryone, ...(words ? { text: words } : {}) })}>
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
function Replaces({ replaces, forEveryone }: { replaces: NonNullable<Lesson["replaces"]>; forEveryone: boolean }) {
  const { before, after } = whatItReplaces(replaces, forEveryone);
  return (
    <p className="mt-3 border-l-2 border-foreground/15 pl-3 text-[13px] text-pretty wrap-anywhere text-muted-foreground">
      {before} <q className={after ? undefined : "line-through decoration-foreground/40"}>{replaces.text}</q> {after}
    </p>
  );
}
