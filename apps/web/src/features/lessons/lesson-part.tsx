import { useEffect } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { actions, useIsLessonGone, useLesson } from "@/data/store";
import type { LessonPart as LessonPartData } from "@/data/types";
import { LessonCard } from "./lesson-card";

/** The card where a bot asks whether to always do it your way. It asks for its lesson as it appears, so it shows it as it is now. */
export function LessonPart({ part, threadId }: { part: LessonPartData; threadId: string }) {
  const { lessonId } = part;
  const lesson = useLesson(lessonId);
  const isGone = useIsLessonGone(lessonId, threadId);
  useEffect(() => void actions.loadLessons(threadId), [threadId, lessonId]);
  if (lesson) return <LessonCard lesson={lesson} threadId={threadId} />;
  if (isGone) return null;
  return <Skeleton className="h-40 w-full max-w-[560px] rounded-2xl" aria-label="Loading what the bot asks" />;
}
