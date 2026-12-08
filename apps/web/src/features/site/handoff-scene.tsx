"use client";

import { useEffect, useRef } from "react";
import type { CharacterHandle, LookTarget } from "@botdesk/characters";
import { RotateCcw } from "lucide-react";
import { cn } from "@/lib/utils";
import { flyDot } from "./fly-dot";
import { JOBS } from "./handoff-jobs";
import { chiefSays, storyAt, storySummary } from "./handoff-story";
import { JobPicker } from "./job-picker";
import { SceneApprovalCard } from "./scene-approval-card";
import { SceneBot } from "./scene-bot";
import { SceneMessage } from "./scene-message";
import { TEAM } from "./team";
import { useHandoffJob } from "./use-handoff-job";
import { FINAL_STEP, useHandoffTimeline, type Decision } from "./use-handoff-timeline";
import { useReducedMotion } from "./use-reduced-motion";
import { TEAMMATES, useSceneWires, type WireId } from "./use-scene-wires";

const WIRES: WireId[] = ["ask", ...TEAMMATES, "card"];
/** The step each line draws at, and how long after it (the three hand-offs, 120ms apart). */
const WIRE_AT: Record<WireId, [step: number, delay: number]> = {
  ask: [1, 0],
  first: [3, 0],
  second: [3, 120],
  third: [3, 240],
  card: [FINAL_STEP, 0],
};
const MATE_ROW = "pl-[68px] @min-[760px]/scene:pl-0";

/**
 * The landing page's one motion moment: one ask becomes many. Your message reaches Chief,
 * Chief hands three tasks out, two come back done, and the third teammate stops to ask you
 * before its risky step. The Approve button is real. Replay runs it again, and the visitor
 * can pick another job for the team to play.
 */
export function HandoffScene({ className }: { className?: string }) {
  const stage = useRef<HTMLDivElement>(null);
  const reduced = useReducedMotion();
  const { chosen, shown: job, leaving, swapped, choose } = useHandoffJob(reduced);
  const { step, decision, decide, replay } = useHandoffTimeline(stage, leaving);
  const wires = useSceneWires(stage, job.id);
  const story = storyAt(job, step, decision);

  const chief = useRef<CharacterHandle>(null);
  const first = useRef<CharacterHandle>(null);
  const second = useRef<CharacterHandle>(null);
  const third = useRef<CharacterHandle>(null);
  const mates = [first, second, third];
  const paths = useRef<Partial<Record<WireId, SVGPathElement | null>>>({});
  const dots = useRef<Partial<Record<WireId, SVGGElement | null>>>({});
  /** Where each task dot is now (stage pixels), so the bots can watch it travel. */
  const dotAt = useRef<Partial<Record<WireId, { x: number; y: number }>>>({});
  const flights = useRef(new Set<() => void>());
  const decisionLine = useRef<HTMLParagraphElement>(null);

  // A task dot travels each line as it draws.
  useEffect(() => {
    if (reduced) return;
    for (const id of WIRES) {
      const [at, delay] = WIRE_AT[id];
      if (at !== step) continue;
      const cancel = flyDot(paths.current[id], dots.current[id], delay, (point) => (dotAt.current[id] = point));
      flights.current.add(cancel);
    }
  }, [step, reduced]);

  useEffect(() => {
    const inFlight = flights.current;
    return () => inFlight.forEach((cancel) => cancel());
  }, []);

  /** Stops dots still travelling and reactions still to come, before the scene starts again. */
  function land() {
    flights.current.forEach((cancel) => cancel());
    flights.current.clear();
  }

  // Who looks at what: the dot coming their way, then the card that needs you.
  useEffect(() => {
    const point = (get: () => DOMRect | undefined) => () => {
      const r = get();
      return r ? { x: r.left + r.width / 2, y: r.top + r.height / 2 } : { x: 0, y: 0 };
    };
    const part = (name: string) => point(() => stage.current?.querySelector(`[data-anchor="${name}"]`)?.getBoundingClientRect());
    const dot = (id: WireId) => () => {
      const s = stage.current?.getBoundingClientRect();
      const p = dotAt.current[id];
      return s && p ? { x: s.left + p.x, y: s.top + p.y } : { x: 0, y: 0 };
    };
    const look = (who: React.RefObject<CharacterHandle | null>, target: LookTarget) => who.current?.lookAt(target);
    const team = [first, second, third];

    if (decision || step === 0) [chief, ...team].forEach((who) => look(who, null));
    else if (step === 1) {
      look(chief, dot("ask"));
      team.forEach((who) => look(who, part("chief")));
    } else if (step === 2) look(chief, null);
    else if (step === 3) TEAMMATES.forEach((id, i) => look(team[i], dot(id)));
    else if (step === 4) team.forEach((who) => look(who, null));
    else if (step === FINAL_STEP) {
      [chief, first, second].forEach((who) => look(who, part("card")));
      look(third, null);
    }
  }, [step, decision]);

  // Deciding removes the buttons, so focus moves to the line that says what happened.
  useEffect(() => {
    if (decision) decisionLine.current?.focus();
  }, [decision]);

  function onDecide(next: Exclude<Decision, null>) {
    decide(next);
    if (next === "denied") return third.current?.react("nod");
    [third, chief, first, second].forEach((who, i) => {
      const timer = window.setTimeout(() => who.current?.react("happy"), i * 140);
      flights.current.add(() => clearTimeout(timer));
    });
  }

  // Replay removes its own button, so focus goes to the Approve button if it's back (reduced
  // motion), or else to the scene, which is about to play again.
  const region = useRef<HTMLDivElement>(null);
  const refocus = useRef(false);
  function onReplay() {
    refocus.current = true;
    land();
    replay();
  }
  useEffect(() => {
    if (!refocus.current || decision !== null) return;
    refocus.current = false;
    const approve = region.current?.querySelector<HTMLElement>('[data-anchor="card"]:not([inert]) button');
    (approve ?? region.current)?.focus();
  }, [decision, step]);

  // Another job: the scene goes back to the start at once and plays it once the new job is in
  // place. Focus stays on the job you picked.
  function onChoose(id: string) {
    if (id === chosen.id) return;
    land();
    replay();
    choose(id);
  }

  const tracking = step === 0 || decision !== null;
  const done = step === FINAL_STEP;

  return (
    <div
      ref={region}
      tabIndex={-1}
      role="region"
      aria-label="A hand-off, played out"
      className={cn(
        "site-panel relative rounded-[28px] bg-(--site-panel) p-5 text-(--site-ink) shadow-[0_32px_80px_-32px_rgb(8_6_60/0.55)] sm:p-8 lg:p-10 dark:ring-1 dark:ring-white/10",
        className,
      )}
    >
      <JobPicker jobs={JOBS} value={chosen.id} onChange={onChoose} className="mb-8 lg:mb-10" />
      {/* Read when the job changes, so a screen reader hears the new story. */}
      <p className="sr-only" aria-live="polite">
        {storySummary(job)}
      </p>
      <div ref={stage} className="@container/scene relative">
        <svg aria-hidden className="pointer-events-none absolute top-0 left-0 overflow-visible" width={wires?.width ?? 0} height={wires?.height ?? 0}>
          {wires &&
            WIRES.map((id) => {
              const [at, delay] = WIRE_AT[id];
              const on = step >= at;
              return (
                <path
                  key={id}
                  ref={(el) => {
                    paths.current[id] = el;
                  }}
                  d={wires.paths[id]}
                  pathLength={1}
                  className="scene-wire"
                  data-on={on || undefined}
                  style={{ transitionDelay: on && delay ? `${delay}ms` : undefined }}
                />
              );
            })}
          {WIRES.map((id) => (
            <g
              key={id}
              ref={(el) => {
                dots.current[id] = el;
              }}
              opacity={0}
            >
              <circle r={9} className="scene-dot-halo" />
              <circle r={4} className="scene-dot" />
            </g>
          ))}
        </svg>

        <div className="relative mx-auto grid max-w-[560px] gap-y-8 @min-[760px]/scene:max-w-none @min-[760px]/scene:grid-cols-[minmax(0,0.95fr)_minmax(0,1fr)_minmax(0,1.2fr)] @min-[760px]/scene:items-center @min-[760px]/scene:gap-x-16">
          <div className="flex flex-col gap-8 @min-[760px]/scene:gap-10">
            <SceneMessage job={job} leaving={leaving} />
            <SceneBot
              id="chief"
              bot={TEAM.chief}
              state={story.chief}
              track={tracking}
              handle={chief}
              className="items-start @min-[760px]/scene:flex-col @min-[760px]/scene:items-center @min-[760px]/scene:text-center"
              characterClassName="w-16 @min-[760px]/scene:w-28"
            >
              <p
                data-shown={step >= 3 || undefined}
                className="scene-arrive mt-3 w-fit max-w-[260px] rounded-2xl bg-muted px-3.5 py-2 text-left font-sans text-sm leading-snug text-foreground @min-[760px]/scene:mx-auto"
              >
                {chiefSays(job, decision)}
              </p>
            </SceneBot>
          </div>

          <div className={cn("flex flex-col gap-5 @min-[760px]/scene:gap-7", MATE_ROW)}>
            {TEAMMATES.map((id, i) => (
              <SceneBot
                key={id}
                id={id}
                bot={TEAM[job.mates[i].bot]}
                state={story.mates[i]}
                track={tracking || (id === "third" && done)}
                handle={mates[i]}
                // Another bot takes this place in the job just picked.
                leaving={leaving && chosen.mates[i].bot !== job.mates[i].bot}
                enter={swapped}
                // As wide as its words, so the line to the approval card starts where they end.
                className="w-fit"
                characterClassName="w-11 @min-[760px]/scene:w-16"
              />
            ))}
          </div>

          <div className={cn("@min-[760px]/scene:self-end", MATE_ROW)}>
            <SceneApprovalCard job={job} shown={done} decision={decision} onDecide={onDecide} decisionRef={decisionLine} />
          </div>
        </div>
      </div>

      <div className="mt-4 flex min-h-11 justify-end">
        {(reduced ? decision !== null : done) && (
          <button
            type="button"
            onClick={onReplay}
            className="site-press inline-flex h-11 items-center gap-2 rounded-full px-4 text-[15px] font-medium text-(--site-muted) hover:bg-(--site-line) hover:text-(--site-ink)"
          >
            <RotateCcw className="size-4" aria-hidden /> {reduced ? "Start over" : "Replay"}
          </button>
        )}
      </div>
    </div>
  );
}
