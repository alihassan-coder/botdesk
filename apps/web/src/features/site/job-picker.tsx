import { useId } from "react";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { cn } from "@/lib/utils";
import type { HandoffJob } from "./handoff-jobs";

interface JobPickerProps {
  jobs: readonly HandoffJob[];
  value: string;
  onChange: (id: string) => void;
  className?: string;
}

/*
 * The picked job is ink on the panel, like your message in the scene: it is what you asked.
 * site-press gives the quick colour change (150ms) and the press to 0.96.
 */
const ITEM = cn(
  "site-press tap-target h-9 rounded-full px-3.5 text-[15px] font-medium text-(--site-muted)",
  "hover:bg-(--site-line) hover:text-(--site-ink)",
  "data-[state=on]:bg-foreground data-[state=on]:text-background data-[state=on]:hover:bg-foreground data-[state=on]:hover:text-background",
);

/**
 * The jobs a visitor can give the team. Picking one plays its hand-off from the start.
 * Arrow keys move between them, and Space or Enter picks one.
 */
export function JobPicker({ jobs, value, onChange, className }: JobPickerProps) {
  const label = useId();
  return (
    <div className={cn("@container/jobs flex flex-wrap items-center gap-x-4 gap-y-2.5", className)}>
      <p id={label} className="text-[15px] font-medium text-(--site-muted)">
        Try a job
      </p>
      <ToggleGroup
        type="single"
        value={value}
        // Pressing the picked job again would clear it; one job is always picked.
        onValueChange={(next) => next && onChange(next)}
        aria-labelledby={label}
        spacing={1}
        className="rounded-full bg-(--site-sunken) p-1 ring-1 ring-(--site-line) ring-inset"
      >
        {jobs.map((job) => (
          // Where the full names don't fit on one line (phones), each shows its one-word name.
          // The full name is always the accessible one, and it holds the word on screen.
          <ToggleGroupItem key={job.id} value={job.id} aria-label={job.label} className={ITEM}>
            <span className="@min-[23rem]/jobs:hidden">{job.short}</span>
            <span className="hidden @min-[23rem]/jobs:inline">{job.label}</span>
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
    </div>
  );
}
