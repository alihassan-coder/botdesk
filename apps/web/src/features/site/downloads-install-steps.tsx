import { ChevronDown } from "lucide-react";
import type { DesktopSystem } from "@/lib/desktop-release";
import { cn } from "@/lib/utils";
import { SYSTEMS } from "./desktop-systems";

interface DownloadsInstallStepsProps {
  system: DesktopSystem;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  className?: string;
}

/** A step's words, with `backticks` shown as code. */
function withCode(step: string) {
  return step.split("`").map((part, i) =>
    i % 2 ? (
      <code
        key={i}
        className="rounded-md border border-(--site-line) bg-(--site-panel) px-1.5 py-px font-mono text-[0.88em] [overflow-wrap:anywhere] text-(--site-ink)"
      >
        {part}
      </code>
    ) : (
      part
    ),
  );
}

/**
 * Installing a system's app the first time, folded under its card so the downloads stay easy to
 * scan. A native disclosure: it opens without JavaScript, and find-in-page still reaches the steps.
 */
export function DownloadsInstallSteps({ system, open, onOpenChange, className }: DownloadsInstallStepsProps) {
  const { name, install } = SYSTEMS[system];
  const Steps = install.ordered ? "ol" : "ul";

  return (
    <details open={open} onToggle={(event) => onOpenChange(event.currentTarget.open)} className={cn("group/steps", className)}>
      <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-4 rounded-[inherit] px-6 text-[16px] font-semibold select-none group-open/steps:rounded-b-none hover:bg-(--site-ink)/[0.03] xl:px-7 [&::-webkit-details-marker]:hidden">
        <span>
          How to install<span className="sr-only"> on {name}</span>
        </span>
        <ChevronDown
          aria-hidden
          className="size-5 shrink-0 text-(--site-muted) transition-transform duration-200 ease-out group-open/steps:rotate-180 motion-reduce:transition-none"
        />
      </summary>
      <Steps className="flex flex-col gap-4 px-6 pt-1 pb-7 xl:px-7">
        {install.steps.map((step, i) => (
          <li key={step} className="grid grid-cols-[24px_1fr] gap-3 text-[15px] leading-relaxed text-(--site-muted)">
            <span
              aria-hidden
              className="mt-[3px] grid size-6 place-items-center rounded-full border border-(--site-line) bg-(--site-panel) text-[12px] font-semibold text-(--site-ink) tabular-nums"
            >
              {install.ordered ? i + 1 : <span className="size-1.5 rounded-full bg-(--site-ink)" />}
            </span>
            <span>{withCode(step)}</span>
          </li>
        ))}
      </Steps>
    </details>
  );
}
