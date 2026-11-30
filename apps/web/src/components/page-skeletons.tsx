import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/*
 * Loading states drawn in the shape of the screen they stand in for, at its sizes and spacing,
 * so nothing moves when the real content arrives. Each one is a single status with one label
 * for screen readers; the bars themselves are hidden from them. shadcn's Skeleton always pulses,
 * so the bars here keep still for people who ask for less motion.
 *
 * No hooks: route fallbacks and loading.tsx files (server) and screens (client) share them.
 */

/** The details pane's width before a saved one is read (ThreadScreen starts it there too). */
const PANE_WIDTH = 340;

function Bar({ className }: { className?: string }) {
  return <Skeleton className={cn("motion-reduce:animate-none", className)} />;
}

/** A line of text to come: the bar sits in a box as tall as the line, so the text takes the same room. */
function TextLine({ line, bar }: { line: string; bar: string }) {
  return (
    <span className={cn("flex items-center", line)}>
      <Bar className={bar} />
    </span>
  );
}

/** A ghost icon button to come: only its icon shows, so the bar is icon-sized inside the button's box. */
function IconSpot({ className }: { className: string }) {
  return (
    <span className={cn("grid shrink-0 place-items-center", className)}>
      <Bar className="size-4 rounded-sm" />
    </span>
  );
}

/** A chat while it opens: header, messages, the message box, and the details pane on wide screens. */
export function ChatSkeleton({ paneOpen = true, paneWidth = PANE_WIDTH }: { paneOpen?: boolean; paneWidth?: number }) {
  return (
    <div role="status" aria-label="Loading the chat" className="flex h-full min-h-0">
      <div aria-hidden className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b px-3 md:px-4">
          <IconSpot className="size-7 md:hidden" />
          <Bar className="size-6 rounded-md" />
          <div className="min-w-0">
            <TextLine line="h-5" bar="h-3 w-32" />
            <TextLine line="h-4" bar="h-2.5 w-20" />
          </div>
          <IconSpot className="ml-auto size-7" />
        </header>
        <Bubbles />
        <ComposerFrame />
      </div>
      {paneOpen && <DetailsPaneBars width={paneWidth} />}
    </div>
  );
}

/** A chat's messages while their first page loads, between the real header and message box. */
export function MessagesSkeleton({ isGroup = false }: { isGroup?: boolean }) {
  return (
    <div role="status" aria-label="Loading messages" className="flex min-h-0 flex-1 flex-col">
      <Bubbles isGroup={isGroup} />
    </div>
  );
}

/* Theirs on the left, yours on the right, as wide as real ones get (a bubble stops at 80% or 560px). */
const BUBBLES = [
  { own: false, size: "h-16 w-[min(68%,480px)]" },
  { own: true, size: "h-10 w-[min(40%,280px)]" },
  { own: false, size: "h-24 w-[min(76%,540px)]" },
  { own: true, size: "h-10 w-[min(30%,220px)]" },
  { own: false, size: "h-14 w-[min(56%,400px)]" },
];

function Bubbles({ isGroup = false }: { isGroup?: boolean }) {
  // The message list's column, scrollbar gutter included, so the bubbles sit where the messages will.
  return (
    <div aria-hidden className="min-h-0 flex-1 overflow-hidden scrollbar-thin scrollbar-gutter-stable">
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-5 px-4 py-6 md:px-6">
        {BUBBLES.map(({ own, size }, i) => (
          // pb-4: the room a message's actions row (copy, read aloud, time) takes under it.
          <div key={i} className={cn("flex gap-2.5 pb-4", own && "justify-end")}>
            {isGroup && !own && <Bar className="mt-0.5 size-6 shrink-0 rounded-md" />}
            <div className={cn("flex min-w-0 flex-1 flex-col gap-2", own && "items-end")}>
              {isGroup && !own && <TextLine line="h-4" bar="h-2.5 w-24" />}
              <Bar className={cn("rounded-2xl", size)} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** The message box's own frame at its empty size: a line to type on, then attach, voice and send. */
function ComposerFrame() {
  return (
    <div className="mx-auto w-full max-w-3xl px-3 pb-3 md:px-6 md:pb-5">
      <div className="rounded-[22px] border bg-background shadow-xs">
        <div className="h-11 px-4 pt-3 pb-1">
          <TextLine line="h-6" bar="h-3 w-40" />
        </div>
        <div className="flex items-center gap-0.5 px-1.5 pb-1.5">
          <IconSpot className="size-8" />
          <IconSpot className="size-8" />
          <Bar className="ml-auto size-8 rounded-full" />
        </div>
      </div>
    </div>
  );
}

/** The details pane: its tab bar, then a bot's profile (avatar, name, buttons, facts). */
function DetailsPaneBars({ width }: { width: number }) {
  return (
    <div aria-hidden style={{ width }} className="hidden shrink-0 border-l xl:flex xl:flex-col">
      <Bar className="mx-4 mt-3 h-8 rounded-lg" />
      <div className="flex flex-col gap-5 p-4">
        <div className="flex flex-col items-start gap-3">
          <Bar className="size-14 rounded-2xl" />
          <div>
            <TextLine line="h-7" bar="h-4 w-32" />
            <TextLine line="h-5" bar="h-3 w-44" />
          </div>
          <div className="flex gap-2">
            <Bar className="h-8 w-16" />
            <Bar className="h-8 w-20" />
          </div>
        </div>
        <div className="grid grid-cols-[110px_1fr] gap-x-3 gap-y-2.5">
          {["w-16", "w-28", "w-24", "w-32", "w-20", "w-24"].map((width, i) => (
            <TextLine key={i} line="h-5" bar={cn("h-3", width)} />
          ))}
        </div>
      </div>
    </div>
  );
}

interface PageSkeletonProps {
  /** What screen readers hear while it loads. */
  label?: string;
  /** The page's title, when the route knows it: the header then reads as it will. */
  title?: string;
  /** Room for one button at the header's end. */
  action?: boolean;
  /** The screen's content column: its width and gap. */
  column?: string;
  children?: React.ReactNode;
}

/** A full page (not a chat) while it loads: the page header, then blocks where its content goes. */
export function PageSkeleton({ label = "Loading the page", title, action = false, column = "max-w-3xl gap-6", children }: PageSkeletonProps) {
  return (
    <div role="status" aria-label={label} className="flex h-full flex-col">
      <header aria-hidden className="flex h-14 shrink-0 items-center gap-2 border-b px-4">
        <IconSpot className="-ml-1 size-7 md:hidden" />
        {title ? <span className="text-base font-semibold tracking-tight">{title}</span> : <TextLine line="h-6" bar="h-3.5 w-28" />}
        {action && <Bar className="ml-auto h-7 w-32" />}
      </header>
      <div aria-hidden className={cn("mx-auto flex w-full flex-col p-4 md:p-8", column)}>
        {children ?? [0, 1, 2].map((i) => <Bar key={i} className="h-28 rounded-2xl" />)}
      </div>
    </div>
  );
}

/** Connect apps → an MCP server → Review tools: the same block the screen shows while its list loads. */
export function ToolReviewSkeleton() {
  return (
    <PageSkeleton label="Loading the tools" title="Review tools" action column="max-w-3xl gap-4">
      <Bar className="h-40 rounded-2xl" />
    </PageSkeleton>
  );
}

/** Edit routine: the form's heading, its fields (Name, Who runs it, What to do, When), the switch, Save. */
export function RoutineFormSkeleton() {
  return (
    <PageSkeleton label="Loading the routine" title="Edit routine" column="max-w-2xl gap-8">
      <div>
        <TextLine line="h-8" bar="h-6 w-44" />
        <TextLine line="mt-1 h-5" bar="h-3.5 w-full max-w-md" />
      </div>
      <div className="flex flex-col gap-5">
        {["h-8", "h-8", "h-24", "h-8"].map((field, i) => (
          <div key={i} className="flex flex-col gap-2">
            <TextLine line="h-5" bar="h-3 w-24" />
            <Bar className={cn("rounded-lg", field)} />
          </div>
        ))}
        <div className="flex items-center gap-2">
          <Bar className="h-[18.4px] w-8 rounded-full" />
          <TextLine line="h-5" bar="h-3 w-44" />
        </div>
      </div>
      <div className="flex gap-2 border-t pt-6">
        <Bar className="h-8 w-28" />
        <Bar className="h-8 w-16" />
      </div>
    </PageSkeleton>
  );
}

/** Where the browser lands after an app's sign-in: how it went, then the way back. */
export function AppCallbackSkeleton() {
  return (
    <PageSkeleton label="Connecting the app" title="Connect apps" column="max-w-xl gap-4">
      <Bar className="h-20 rounded-lg" />
      <Bar className="h-8 w-44 self-start" />
    </PageSkeleton>
  );
}

/** A settings section under the real settings header and links: titled blocks, as SettingsSection draws them. */
export function SettingsSectionSkeleton() {
  return (
    <div role="status" aria-label="Loading settings" className="flex flex-col gap-8">
      {["h-24", "h-40"].map((content, i) => (
        <div key={i} aria-hidden className="flex flex-col gap-4 border-b pb-8 last:border-b-0">
          <div>
            <TextLine line="h-7" bar="h-4 w-36" />
            <TextLine line="mt-0.5 h-5" bar="h-3 w-72 max-w-full" />
          </div>
          <Bar className={cn("rounded-xl", content)} />
        </div>
      ))}
    </div>
  );
}
