import { useEffect, useRef, useState, useTransition } from "react";
import { Pencil, RotateCcw, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Day } from "@/components/time-ago";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { actions, useCurrentUser, useUser } from "@/data/store";
import type { Lesson } from "@/data/types";
import { forWhom, personName, takesPlaceOf, yesTo } from "@/lib/lesson-text";
import { LessonWords } from "./lesson-words";
import { PutBack } from "./put-back";

const TOUCH = "min-h-11 min-w-11 sm:min-h-0 sm:min-w-0";

async function putBack(lesson: Lesson) {
  const result = await actions.answerLesson(lesson.id, yesTo(lesson));
  if (!result.ok) toast.error(result.error);
}

/** One thing a bot was taught: the sentence, who taught it and when, and what you can do about it. */
export function LessonRow({ lesson, onRemoved }: { lesson: Lesson; onRemoved: () => void }) {
  const [draft, setDraft] = useState<string>();
  const [busy, startBusy] = useTransition();
  const editButton = useRef<HTMLButtonElement>(null);
  const backToEdit = useRef(false);
  const isEditing = draft !== undefined;

  useEffect(() => {
    if (isEditing || !backToEdit.current) return;
    backToEdit.current = false;
    editButton.current?.focus();
  }, [isEditing]);

  function closeEdit() {
    backToEdit.current = true;
    setDraft(undefined);
  }

  const save = () =>
    startBusy(async () => {
      const result = await actions.rewordLesson(lesson.id, draft?.trim() ?? "");
      if (result.ok) closeEdit();
      else toast.error(result.error);
    });

  const remove = () =>
    startBusy(async () => {
      const result = await actions.removeLesson(lesson.id);
      if (!result.ok) return void toast.error(result.error);
      onRemoved();
      const gone = result.lesson;
      // When another lesson would make way for it, the list below says so first.
      const isPlain = gone && takesPlaceOf(gone, gone.forEveryone).length === 0;
      toast.success("Removed", isPlain ? { action: { label: "Put back", onClick: () => void putBack(gone) } } : undefined);
    });

  if (isEditing) {
    return (
      <li className="flex flex-col gap-2 p-3">
        <LessonWords value={draft} onChange={setDraft} onCancel={closeEdit} disabled={busy} />
        <div className="flex gap-2">
          <Button size="sm" className="max-sm:h-11" onClick={save} disabled={busy || !draft.trim() || draft.trim() === lesson.text}>{busy && <Spinner />} Save</Button>
          <Button size="sm" variant="ghost" className="max-sm:h-11" onClick={closeEdit} disabled={busy}>Cancel</Button>
        </div>
      </li>
    );
  }

  return (
    <li className="flex items-start gap-2 p-3">
      <div className="min-w-0 flex-1">
        <p className="text-pretty wrap-anywhere">{lesson.text}</p>
        <Taught lesson={lesson} />
        {lesson.didntStick && (
          <p className="mt-1.5 flex items-start gap-1.5 text-xs text-pretty">
            <RotateCcw className="mt-px size-3.5 shrink-0 text-working" aria-hidden />
            <span>Didn&apos;t stick: it was corrected for this again.{lesson.canChange && " Clearer words may help."}</span>
          </p>
        )}
      </div>
      {lesson.canChange && (
        <div className="flex shrink-0">
          <Button ref={editButton} variant="ghost" size="icon-sm" className={TOUCH} onClick={() => setDraft(lesson.text)} disabled={busy} aria-label={`Reword: ${lesson.text}`}>
            <Pencil />
          </Button>
          <Button variant="ghost" size="icon-sm" className={TOUCH} onClick={remove} disabled={busy} aria-label={`Remove: ${lesson.text}`}>
            <Trash2 />
          </Button>
        </div>
      )}
    </li>
  );
}

function Taught({ lesson }: { lesson: Lesson }) {
  const me = useCurrentUser().id;
  const taughtBy = useUser(lesson.taughtBy)?.name;
  const changedBy = useUser(lesson.changedBy)?.name;
  return (
    <p className="mt-0.5 text-xs text-pretty text-muted-foreground">
      {personName(lesson.taughtBy, me, taughtBy)} taught it <Day iso={lesson.answeredAt ?? lesson.createdAt} prefix="on" />, {forWhom(lesson)}.
      {lesson.changedAt && <> {personName(lesson.changedBy, me, changedBy)} reworded it <Day iso={lesson.changedAt} prefix="on" />.</>}
    </p>
  );
}

/** One that was removed, or that a newer one replaced, while it can still be put back. */
export function GoneRow({ lesson }: { lesson: Lesson }) {
  const [busy, startBusy] = useTransition();
  const me = useCurrentUser().id;
  const changedBy = personName(lesson.changedBy, me, useUser(lesson.changedBy)?.name);
  return (
    <li className="flex flex-wrap items-center gap-2 p-3">
      <div className="min-w-40 flex-1 text-muted-foreground">
        <p className="text-pretty wrap-anywhere">{lesson.text}</p>
        <p className="mt-0.5 text-xs">
          {lesson.status === "replaced" ? "Another one took its place" : `${changedBy} removed it`} {lesson.changedAt && <Day iso={lesson.changedAt} prefix="on" />}. It was {forWhom(lesson)}.
        </p>
      </div>
      {lesson.canChange && <PutBack lesson={lesson} label="Put back" busy={busy} onPutBack={() => startBusy(() => putBack(lesson))} />}
    </li>
  );
}
