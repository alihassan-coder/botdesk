import { ArrowRight, Check, ChevronRight, LoaderCircle, Monitor, Repeat } from "lucide-react";
import { PartCard } from "@/features/messages/part-card";
import { TaskStatusBadge } from "@/features/messages/task-status-badge";
import { Avatar } from "./parts";

/** The chat's beats, in order: what has happened so far is everything up to the current beat. */
export const CHAT_BEATS = { thought: 1, reply: 2, handoff: 3, list: 4, done: 7, computer: 8, routine: 9 } as const;
export const LAST_CHAT_BEAT = CHAT_BEATS.routine;

const CHECKLIST = [
  { app: "Inbox", result: "Acme + Globex threads flagged as priority" },
  { app: "LinkedIn", result: "4 profiles skipped (recently contacted)" },
  { app: "Sequencer", result: "36 drafts queued, 0 sent" },
];

const BOT_BUBBLE = "tour-rise w-fit max-w-[88%] rounded-2xl bg-muted px-3.5 py-2.5";

/**
 * Chief's chat, as in the demo, played as it happens: you ask, Chief thinks, hands the drafting to
 * Sales Outbound, ticks the parts off, queues the drafts on its computer and makes it a routine.
 * Each part arrives on its beat, like a chat does; `beat` is how far it has got.
 */
export function ChiefChat({ beat }: { beat: number }) {
  const on = (at: number) => beat >= at;
  return (
    <>
      <p className="max-w-[82%] self-end rounded-2xl bg-foreground px-3.5 py-2.5 text-background">
        Line up tonight&apos;s outbound. Pull the hottest accounts from this week&apos;s threads and queue openers for the top ones.
      </p>
      {on(CHAT_BEATS.thought) && (
        <div className="tour-rise flex items-center gap-1 text-[12.5px] text-muted-foreground">
          <ChevronRight className="size-3.5" /> Thought for 6s
        </div>
      )}
      {on(CHAT_BEATS.reply) && (
        <div className={BOT_BUBBLE}>
          On it. Handing the drafting to <span className="text-brand">@sales</span> and pulling flagged accounts from{" "}
          <span className="text-brand">@inbox</span>.
        </div>
      )}
      {on(CHAT_BEATS.handoff) && (
        <PartCard className="tour-rise text-[13px]">
          <div className="flex items-center gap-1.5">
            <Avatar botId="chief" size="sm" plain />
            <span className="font-medium">Chief</span>
            <ArrowRight className="size-3.5 text-muted-foreground" />
            <Avatar botId="sales" size="sm" plain />
            <span className="font-medium">Sales Outbound</span>
            <span className="text-muted-foreground max-sm:hidden">@sales</span>
            <span className="ml-auto">
              <TaskStatusBadge status={on(CHAT_BEATS.done) ? "done" : "working"} />
            </span>
          </div>
          <div className="mt-2">Draft openers for tonight&apos;s top accounts</div>
        </PartCard>
      )}
      {on(CHAT_BEATS.list) && (
        <PartCard className="tour-rise text-[13px]">
          <div className="font-medium">Tonight&apos;s outbound</div>
          <ul className="mt-2 space-y-1.5">
            {CHECKLIST.map(({ app, result }, i) => (
              <li key={app} className="flex items-center gap-2">
                <Tick done={on(CHAT_BEATS.list + 1 + i)} />
                <span>
                  <span className="font-medium">{app}</span>
                  <span className="text-muted-foreground"> → {result}</span>
                </span>
              </li>
            ))}
          </ul>
        </PartCard>
      )}
      {on(CHAT_BEATS.computer) && (
        <PartCard className="tour-rise flex items-center gap-3 text-[13px]">
          <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-muted">
            <Monitor className="size-4" />
          </span>
          <span className="min-w-0 flex-1 leading-snug">
            <span className="block font-medium">Queue drafts in the sequencer</span>
            <span className="block text-[12px] text-muted-foreground">LinkedIn · 42 steps</span>
          </span>
          <TaskStatusBadge status="done" />
        </PartCard>
      )}
      {on(CHAT_BEATS.routine) && (
        <>
          <span className="tour-rise inline-flex w-fit items-center gap-1.5 rounded-full border px-3 py-1 text-[12px] text-muted-foreground">
            <Repeat className="size-3.5" /> Created a routine: <span className="font-medium text-foreground">Overnight outbound</span>
          </span>
          <div className={BOT_BUBBLE}>Done. The 36 drafts wait in the queue, and Overnight outbound now runs every Monday. I&apos;ll ask before the first send.</div>
        </>
      )}
    </>
  );
}

/** A checklist line's mark: a turning ring while that part is going, a tick once it's done. */
function Tick({ done }: { done: boolean }) {
  return done ? (
    <Check
      key="done"
      className="size-3.5 shrink-0 text-success transition-[opacity,scale] duration-200 starting:scale-50 starting:opacity-0"
      strokeWidth={2.5}
    />
  ) : (
    <LoaderCircle key="going" className="size-3.5 shrink-0 text-muted-foreground motion-safe:animate-spin" />
  );
}
