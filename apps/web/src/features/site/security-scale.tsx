import { SECURITY_LEVELS } from "@/features/bots/security-levels";
import { cn } from "@/lib/utils";

const START = "ask-before-acting";

/**
 * The four security levels as one scale, strictest first, with the app's own words for each.
 * New bots start at Ask before acting, so that stop is filled in.
 */
export function SecurityScale() {
  return (
    <div>
      <h3 className="text-[26px] leading-tight font-bold tracking-[-0.02em]">Choose how much each bot may do alone.</h3>
      {/* The scale's rail (::before): down the left on phones, across the top from tablets up. */}
      <ol className="relative mt-8 grid gap-6 before:absolute before:top-2 before:bottom-2 before:left-[5px] before:w-px before:bg-(--site-line) md:grid-cols-4 md:gap-8 md:before:top-[5px] md:before:right-0 md:before:bottom-auto md:before:left-0 md:before:h-px md:before:w-auto">
        {SECURITY_LEVELS.map((level) => {
          const start = level.value === START;
          return (
            <li key={level.value} className="relative pl-8 md:pt-8 md:pl-0">
              <span
                aria-hidden
                className={cn(
                  "absolute top-1.5 left-0 size-[11px] rounded-full border-2 md:top-0",
                  start ? "border-(--site-accent) bg-(--site-accent)" : "border-(--site-line) bg-(--site-ground)",
                )}
              />
              <p className="text-[17px] font-semibold">{level.label}</p>
              {start && <p className="text-[15px] font-medium text-(--site-accent)">New bots start here</p>}
              <p className="mt-1.5 text-[15px] leading-relaxed text-(--site-muted)">{level.description}</p>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
