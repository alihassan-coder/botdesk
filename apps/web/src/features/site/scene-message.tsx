import { cn } from "@/lib/utils";
import { JOBS, type HandoffJob } from "./handoff-jobs";

/*
 * A new message replaces the old one: it fades out with a little blur in 150ms (an exit), and
 * the next fades in from the same in 250ms. With reduced motion it swaps at once.
 */
const FADE =
  "motion-safe:transition-[opacity,filter] motion-safe:duration-250 motion-safe:ease-[cubic-bezier(0.23,1,0.32,1)] data-leaving:opacity-0 motion-safe:data-leaving:blur-[4px] motion-safe:data-leaving:duration-150";
const OFF = "opacity-0 motion-safe:blur-[4px]";

/**
 * Your message to Chief, for the job on stage. Every job's message is laid in the same place
 * and only this one shows, so the place is as tall as the longest message and nothing below
 * moves when the job changes. The bubble itself fits its own words.
 */
export function SceneMessage({ job, leaving }: { job: HandoffJob; leaving: boolean }) {
  return (
    <div className="ml-auto max-w-[85%] @min-[760px]/scene:mx-0 @min-[760px]/scene:max-w-none">
      <p className="mb-1.5 text-right text-sm font-medium text-(--site-muted) @min-[760px]/scene:text-left">You</p>
      <div className="grid items-start">
        {JOBS.map((each) => {
          const on = each.id === job.id;
          return (
            <p
              key={each.id}
              data-anchor={on ? "msg" : undefined}
              data-leaving={(on && leaving) || undefined}
              aria-hidden={!on || undefined}
              style={on ? undefined : { visibility: "hidden" }}
              className={cn(
                "[grid-area:1/1] rounded-2xl bg-foreground px-4 py-2.5 font-sans text-[15px] leading-snug text-background",
                FADE,
                !on && OFF,
              )}
            >
              {each.message}
            </p>
          );
        })}
      </div>
    </div>
  );
}
