"use client";

import { useEffect, useRef } from "react";
import type { CharacterHandle, LookTarget } from "@botdesk/characters";
import { RotateCcw } from "lucide-react";
import { cn } from "@/lib/utils";
import { chiefSays, storyAt } from "./handoff-story";
import { SceneApprovalCard } from "./scene-approval-card";
import { SceneBot } from "./scene-bot";
import { TEAM } from "./team";
import { FINAL_STEP, useHandoffTimeline, type Decision } from "./use-handoff-timeline";
import { TEAMMATES, useSceneWires, type WireId } from "./use-scene-wires";

const WIRES: WireId[] = ["ask", "researcher", "sales", "inbox", "card"];
/** The step each line draws at, and how long after it (the three hand-offs, 120ms apart). */
const WIRE_AT: Record<WireId, [step: number, delay: number]> = {
  ask: [1, 0],
  researcher: [3, 0],
  sales: [3, 120],
  inbox: [3, 240],
  card: [FINAL_STEP, 0],
};
const MATE_ROW = "pl-[68px] @min-[760px]/scene:pl-0";

/**
 * The landing page's one motion moment: one ask becomes many. Your message reaches Chief,
 * Chief hands three tasks out, two come back done, and Inbox Manager stops to ask you before
 * it sends an email. The Approve button is real. Replay runs it again.
 */
export function HandoffScene({ className }: { className?: string }) {
  const stage = useRef<HTMLDivElement>(null);
  const { step, decision, decide, replay, reduced } = useHandoffTimeline(stage);
  const wires = useSceneWires(stage);
  const story = storyAt(step, decision);

  const chief = useRef<CharacterHandle>(null);
  const researcher = useRef<CharacterHandle>(null);
  const sales = useRef<CharacterHandle>(null);
  const inbox = useRef<CharacterHandle>(null);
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
      const cancel = fly(paths.current[id], dots.current[id], delay, (point) => (dotAt.current[id] = point));
      flights.current.add(cancel);
    }
  }, [step, reduced]);

  useEffect(() => {
    const inFlight = flights.current;
    return () => inFlight.forEach((cancel) => cancel());
  }, []);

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
    const mates = [researcher, sales, inbox];

    if (decision || step === 0) [chief, ...mates].forEach((who) => look(who, null));
    else if (step === 1) {
      look(chief, dot("ask"));
      mates.forEach((who) => look(who, part("chief")));
    } else if (step === 2) look(chief, null);
    else if (step === 3) TEAMMATES.forEach((id, i) => look(mates[i], dot(id)));
    else if (step === 4) mates.forEach((who) => look(who, null));
    else if (step === FINAL_STEP) {
      [chief, researcher, sales].forEach((who) => look(who, part("card")));
      look(inbox, null);
    }
  }, [step, decision]);

  // Deciding removes the buttons, so focus moves to the line that says what happened.
  useEffect(() => {
    if (decision) decisionLine.current?.focus();
  }, [decision]);

  function onDecide(next: Exclude<Decision, null>) {
    decide(next);
    if (next === "denied") return inbox.current?.react("nod");
    [inbox, chief, researcher, sales].forEach((who, i) => {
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
    replay();
  }
  useEffect(() => {
    if (!refocus.current || decision !== null) return;
    refocus.current = false;
    const approve = region.current?.querySelector<HTMLElement>('[data-anchor="card"]:not([inert]) button');
    (approve ?? region.current)?.focus();
  }, [decision, step]);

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
      <p className="sr-only">
        You ask Chief to get you ready for Thursday&apos;s Globex meeting. Chief hands three tasks to Researcher, Sales Outbound and
        Inbox Manager. Two come back done; Inbox Manager stops to ask you before it sends an email.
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
            <div className="ml-auto max-w-[85%] @min-[760px]/scene:mx-0 @min-[760px]/scene:max-w-none">
              <p className="mb-1.5 text-right text-sm font-medium text-(--site-muted) @min-[760px]/scene:text-left">You</p>
              <p data-anchor="msg" className="rounded-2xl bg-foreground px-4 py-2.5 font-sans text-[15px] leading-snug text-background">
                Get me ready for Thursday&apos;s Globex meeting.
              </p>
            </div>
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
                {chiefSays(decision)}
              </p>
            </SceneBot>
          </div>

          <div className={cn("flex flex-col gap-5 @min-[760px]/scene:gap-7", MATE_ROW)}>
            {TEAMMATES.map((id) => (
              <SceneBot
                key={id}
                id={id}
                bot={TEAM[id]}
                state={story[id]}
                track={tracking || (id === "inbox" && done)}
                handle={{ researcher, sales, inbox }[id]}
                // As wide as its words, so the line to the approval card starts where they end.
                className="w-fit"
                characterClassName="w-11 @min-[760px]/scene:w-16"
              />
            ))}
          </div>

          <div className={cn("@min-[760px]/scene:self-end", MATE_ROW)}>
            <SceneApprovalCard shown={done} decision={decision} onDecide={onDecide} decisionRef={decisionLine} />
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

/** Moves a dot along a line in 600ms, easing out like the line's own drawing. Returns a cancel. */
function fly(
  path: SVGPathElement | null | undefined,
  dot: SVGGElement | null | undefined,
  delay: number,
  onMove: (point: { x: number; y: number }) => void,
): () => void {
  if (!path || !dot || typeof path.getTotalLength !== "function" || typeof requestAnimationFrame !== "function") return () => {};
  const length = path.getTotalLength();
  let frame = 0;
  const timer = window.setTimeout(() => {
    const start = performance.now();
    const tick = (now: number) => {
      const p = Math.min(1, (now - start) / 600);
      const { x, y } = path.getPointAtLength(length * (1 - (1 - p) ** 4));
      dot.setAttribute("transform", `translate(${x} ${y})`);
      dot.setAttribute("opacity", p < 1 ? "1" : "0");
      onMove({ x, y });
      if (p < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
  }, delay);
  return () => {
    clearTimeout(timer);
    cancelAnimationFrame(frame);
    dot.setAttribute("opacity", "0");
  };
}
