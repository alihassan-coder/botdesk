import { useState, type CSSProperties } from "react";
import { CalendarClock, ChevronRight, LoaderCircle, MessageSquare, Pencil, Play, Plus, ScanEye, Trash2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { BY_ID, ROUTINES, type DemoRoutine } from "./demo-data";
import { Avatar, Btn, PageTitle, Toggle, TopBar } from "./parts";
import type { DemoState, Dispatch } from "./use-demo";

/**
 * Routines, as the app lists them: one card each with its bot, schedule, how it was made, its last
 * run and its steps. The switch, Run now, Edit (opens the steps) and Delete all work.
 */
export function RoutinesView({ state, act }: { state: DemoState; act: Dispatch }) {
  const left = ROUTINES.filter((each) => !state.deleted.includes(each.id));
  const on = left.filter((each) => !state.off.includes(each.id)).length;
  return (
    <>
      <TopBar
        actions={
          <Btn look="solid">
            <Plus /> New routine
          </Btn>
        }
      >
        <span className="text-[14px] font-semibold">Routines</span>
      </TopBar>
      <div className="tour-scroll min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-[640px] px-5 py-6 text-[13px]">
          <PageTitle title="Routines" line={`${on} of ${left.length} running. A bot learns a routine by watching you once, or when you ask in chat.`} />
          <div className="mt-5 space-y-3">
            {left.map((routine, i) => (
              <Card key={routine.id} routine={routine} order={i + 1} state={state} act={act} />
            ))}
            {left.length === 0 && <p className="text-muted-foreground">No routines left. Ask a bot in chat to make one.</p>}
          </div>
        </div>
      </div>
    </>
  );
}

function Card({ routine, order, state, act }: { routine: DemoRoutine; order: number; state: DemoState; act: Dispatch }) {
  const [open, setOpen] = useState(false);
  const on = !state.off.includes(routine.id);
  const running = state.running.includes(routine.id);
  const last = state.ranNow.includes(routine.id) ? { ok: true, text: "Last run worked · just now" } : routine.last;
  const run = () => {
    act({ type: "runRoutine", id: routine.id, phase: "start" });
    window.setTimeout(() => act({ type: "runRoutine", id: routine.id, phase: "end" }), 1800);
  };
  return (
    <div className={cn("tour-rise rounded-2xl border p-4 transition-opacity duration-200", !on && "opacity-60")} style={{ "--i": order } as CSSProperties}>
      <div className="flex items-start gap-3">
        <Avatar botId={routine.botId} plain />
        <div className="min-w-0 flex-1">
          <div className="text-[14px] font-semibold">{routine.name}</div>
          <div className="text-muted-foreground">{routine.about}</div>
        </div>
        <Toggle on={on} onClick={() => act({ type: "toggleRoutine", id: routine.id })} />
      </div>
      <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 pl-12 text-[12px] text-muted-foreground">
        <span className="inline-flex items-center gap-1">
          <CalendarClock className="size-3.5" /> {routine.when}
        </span>
        <span className="inline-flex items-center gap-1">
          {routine.made === "chat" ? <MessageSquare className="size-3.5" /> : <ScanEye className="size-3.5" />}
          {routine.made === "chat" ? "Made from a chat" : "Recorded by watching you"}
        </span>
        <span>Run by {BY_ID[routine.botId].name}</span>
        {running ? (
          <span className="inline-flex items-center gap-1 text-foreground">
            <LoaderCircle className="size-3.5 motion-safe:animate-spin" /> Running…
          </span>
        ) : (
          last && <span className={last.ok ? "text-emerald-700 dark:text-emerald-400" : "text-brand"}>{last.text}</span>
        )}
      </div>
      <button
        type="button"
        tabIndex={-1}
        onClick={() => setOpen((was) => !was)}
        className="mt-2 ml-12 inline-flex cursor-pointer items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground"
      >
        <ChevronRight className={cn("size-3.5 transition-transform duration-200", open && "rotate-90")} />
        {routine.steps.length} steps
      </button>
      <div className={cn("grid pl-12 transition-[grid-template-rows] duration-300 ease-[cubic-bezier(0.23,1,0.32,1)]", open ? "grid-rows-[1fr]" : "grid-rows-[0fr]")}>
        <ol className="list-decimal overflow-hidden pl-4 text-[12.5px] marker:text-muted-foreground">
          {routine.steps.map((step) => (
            <li key={step} className="pt-1">
              {step}
            </li>
          ))}
        </ol>
      </div>
      <div className="mt-3 flex gap-1.5 border-t pt-3">
        <Btn onClick={run} disabled={running || !on}>
          <Play /> Run now
        </Btn>
        <Btn look="ghost" onClick={() => setOpen(true)}>
          <Pencil /> Edit
        </Btn>
        <Btn look="ghost" onClick={() => act({ type: "deleteRoutine", id: routine.id })}>
          <Trash2 /> Delete
        </Btn>
      </div>
    </div>
  );
}
