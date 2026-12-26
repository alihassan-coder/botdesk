import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import type { Lesson } from "@/data/types";
import { takesPlaceOf, whatPuttingBackDoes } from "@/lib/lesson-text";
import { cn } from "@/lib/utils";

interface PutBackProps {
  lesson: Lesson;
  label: string;
  busy: boolean;
  onPutBack: () => void;
  className?: string;
}

/** Back to work by it. When another lesson took its place, that one goes, so it says so first. */
export function PutBack({ lesson, label, busy, onPutBack, className }: PutBackProps) {
  const [isAsking, setIsAsking] = useState(false);
  const question = useRef<HTMLParagraphElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const wasAsking = useRef(false);

  useEffect(() => {
    if (isAsking) question.current?.focus();
    else if (wasAsking.current) button.current?.focus();
    wasAsking.current = isAsking;
  }, [isAsking]);

  const isPlain = takesPlaceOf(lesson, lesson.forEveryone).length === 0; // it can become so while it asks
  if (!isAsking || isPlain) {
    return (
      <Button ref={button} size="sm" variant="outline" className={cn("max-sm:h-11", className)} disabled={busy} aria-label={`${label}: ${lesson.text}`} onClick={() => (isPlain ? onPutBack() : setIsAsking(true))}>
        {busy && <Spinner />} {label}
      </Button>
    );
  }
  return (
    <div role="group" aria-label={`${label}?`} className={cn("w-full", className)}>
      <p ref={question} tabIndex={-1} className="rounded-sm text-[13px] text-pretty wrap-anywhere text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring/50">
        {whatPuttingBackDoes(lesson)}
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <Button size="sm" className="max-sm:h-11" disabled={busy} onClick={onPutBack}>{busy && <Spinner />} {label}</Button>
        <Button size="sm" variant="ghost" className="max-sm:h-11" disabled={busy} onClick={() => setIsAsking(false)}>Leave it</Button>
      </div>
    </div>
  );
}
