import { useCallback, useId, useSyncExternalStore } from "react";
import { ChevronRight } from "lucide-react";
import { isSectionFolded, setSectionFolded, subscribeToSections } from "@/lib/sidebar-sections";
import { cn } from "@/lib/utils";

/**
 * A sidebar section you can fold with one click, like VS Code's side bar: a quiet header with a
 * chevron, then its rows. Folding is remembered in this browser. `forceOpen` (a search is on)
 * shows the rows whatever was chosen. On the icon rail the header hides and the rows always show,
 * since there's nothing there to unfold them with (so the rows are hidden with CSS, not removed).
 */
export function SidebarSection({
  id,
  title,
  count,
  forceOpen = false,
  children,
}: {
  id: string;
  title: string;
  /** Shown beside the title while folded, so you know what's inside. */
  count?: number;
  forceOpen?: boolean;
  children: React.ReactNode;
}) {
  // The server knows nothing of this browser: every section renders open, then the saved choice applies.
  const folded = useSyncExternalStore(
    subscribeToSections,
    useCallback(() => isSectionFolded(id), [id]),
    () => false,
  );
  const open = forceOpen || !folded;
  const contentId = useId();

  return (
    <section aria-label={title} data-state={open ? "open" : "closed"} className="group/section">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={contentId}
        disabled={forceOpen}
        onClick={() => setSectionFolded(id, open)}
        className={cn(
          "flex h-7 w-full items-center gap-1 rounded-md px-1.5 text-left text-xs font-medium text-muted-foreground outline-none",
          "hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 focus-visible:ring-sidebar-ring",
          "disabled:cursor-default disabled:hover:bg-transparent disabled:hover:text-muted-foreground group-data-[collapsible=icon]:hidden",
        )}
      >
        <ChevronRight
          aria-hidden
          className="size-3.5 shrink-0 group-data-[state=open]/section:rotate-90 motion-safe:transition-transform motion-safe:duration-150"
        />
        <span className="flex-1 truncate">{title}</span>
        {!open && count !== undefined && <span className="tabular-nums">{count}</span>}
      </button>
      <div id={contentId} className="group-data-[state=closed]/section:hidden group-data-[collapsible=icon]:block!">
        {children}
      </div>
    </section>
  );
}
