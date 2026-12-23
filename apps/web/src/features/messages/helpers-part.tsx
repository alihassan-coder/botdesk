import { useState } from "react";
import { Check, X } from "lucide-react";
import { Spinner } from "@/components/ui/spinner";
import { TraceCollapsible, TraceCollapsibleContent, TraceCollapsibleTrigger, TraceIcon, TraceLine, TraceTitle } from "@/components/ui/trace";
import type { Helper, HelpersPart as HelpersPartData } from "@/data/types";
import { helperNow, helpersAside, helpersSummary, pagesNotListed, siteOf } from "@/lib/helper-words";
import { cn } from "@/lib/utils";

/**
 * The readers a bot sent out at the same time (ADR 0047): what each one looks for and is doing now. Once
 * they're all back it folds into one line, which opens to the pages each of them read.
 */
export function HelpersPart({ part }: { part: HelpersPartData }) {
  const isWorking = part.helpers.some((h) => h.status === "working");
  // Open while they work, unless someone folded it (or opened it again).
  const [chosen, setChosen] = useState<boolean>();
  const aside = helpersAside(part.helpers);
  const notListed = pagesNotListed(part);
  const Outcome = part.helpers.every((h) => h.status === "failed") ? X : Check;

  return (
    <TraceCollapsible open={chosen ?? isWorking} onOpenChange={setChosen} className="max-w-[560px]">
      <TraceCollapsibleTrigger>
        <TraceLine status={isWorking ? "running" : undefined} className="text-[13px]">
          <TraceIcon>{isWorking ? <Spinner className="size-3.5 motion-reduce:animate-none" /> : <Outcome className="size-3.5" />}</TraceIcon>
          <TraceTitle>{helpersSummary(part)}</TraceTitle>
          {/* The space is for screen readers, which run the two together without it. */}
          {aside && <>{" "}<span className="shrink-0 tabular-nums">· {aside}</span></>}
        </TraceLine>
      </TraceCollapsibleTrigger>
      <TraceCollapsibleContent>
        <ul className="flex flex-col gap-2.5 py-0.5 text-[13px] leading-snug">
          {part.helpers.map((helper) => <HelperRow key={helper.n} helper={helper} />)}
        </ul>
        {notListed && <p className="pt-1.5 text-xs">{notListed}</p>}
      </TraceCollapsibleContent>
    </TraceCollapsible>
  );
}

const STATUS_WORDS: Record<Helper["status"], string> = { working: "Working: ", done: "Done: ", failed: "Found nothing: " };

function HelperRow({ helper }: { helper: Helper }) {
  const { status, lookingFor, pages, error } = helper;
  return (
    <li className="flex min-w-0 items-start gap-2">
      <TraceIcon className="mt-px">
        {status === "working" ? <Spinner className="size-3.5 motion-reduce:animate-none" /> : status === "done" ? <Check className="size-3.5" /> : <X className="size-3.5" />}
      </TraceIcon>
      <div className="flex min-w-0 flex-col gap-0.5">
        {/* The icons are decoration; this is what a screen reader says. */}
        <p className={cn(status === "working" && "text-foreground")}><span className="sr-only">{STATUS_WORDS[status]}</span>{lookingFor}</p>
        {status === "working" && <p className="truncate text-xs">{helperNow(helper)}</p>}
        {status === "failed" && error && <p className="text-xs text-pretty">{error}</p>}
        {status !== "working" && pages.length > 0 && <PagesRead pages={pages} />}
      </div>
    </li>
  );
}

function PagesRead({ pages }: { pages: Helper["pages"] }) {
  return (
    <ul aria-label="Pages it read" className="flex flex-col gap-0.5 text-xs">
      {pages.map(({ title, url }) => (
        <li key={url} className="flex min-w-0 gap-1.5">
          <a href={url} target="_blank" rel="noopener noreferrer nofollow" className="truncate underline decoration-border underline-offset-2 hover:text-foreground hover:decoration-current">{title}</a>
          {/* Without room for all of it, its start goes: never its end, and never the whole title. */}
          <span className="flex max-w-3/5 shrink-0 justify-end overflow-hidden whitespace-nowrap">{siteOf(url)}</span>
        </li>
      ))}
    </ul>
  );
}
