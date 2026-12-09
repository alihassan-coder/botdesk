"use client";

import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { useDetectedSystem } from "../use-detected-system";
import { useReducedMotion } from "../use-reduced-motion";
import { whenSeen } from "../when-seen";
import { ApprovalsView } from "./approvals-view";
import { AppsView } from "./apps-view";
import { ChatView } from "./chat-view";
import { LAST_CHAT_BEAT } from "./chief-chat";
import { APPROVALS } from "./demo-data";
import { RoutinesView } from "./routines-view";
import { TitleBar } from "./title-bar";
import { TOUR, type TourView } from "./tour";
import { useDemo, type DemoState } from "./use-demo";
import { WindowSidebar } from "./window-sidebar";

type Tone = "onField" | "onGround";

/** The pause before each beat of Chief's chat: it thinks, answers, hands off, ticks three things off, queues, makes a routine. */
const BEAT_GAPS = [700, 600, 800, 800, 700, 600, 700, 800, 900];

/** The tab that matches what the window shows: Chief's details panel is "Set each bot's limits". */
function tabFor(state: DemoState): TourView {
  if (state.screen === "chat") return state.panel && state.botId === "chief" ? "bot" : "chat";
  return state.screen;
}

const TAB: Record<Tone, { idle: string; picked: string }> = {
  onField: { idle: "text-white/80 hover:bg-white/12 hover:text-white", picked: "bg-white text-[#0e0e14]" },
  onGround: { idle: "text-(--site-muted) hover:bg-(--site-sunken) hover:text-(--site-ink)", picked: "bg-(--site-ink) text-(--site-ground)" },
};

const FRAME: Record<Tone, string> = {
  onField: "shadow-[0_0_0_1px_rgb(255_255_255/0.16),0_50px_120px_-40px_rgb(8_4_70/0.7)]",
  onGround: "shadow-[0_0_0_1px_rgb(14_14_20/0.1),0_40px_100px_-40px_rgb(14_14_20/0.35)] dark:shadow-[0_0_0_1px_rgb(255_255_255/0.1),0_40px_120px_-40px_rgb(59_48_255/0.45)]",
};

/**
 * BotDesk as it is, in a window: the real app's sidebar and its screens, light or dark with the
 * site, working on sample data. The tabs pick a screen; inside, everything does what it does in
 * the app (a bot's row opens its chat, Approve sends, a switch pauses a routine, Connect connects),
 * and nothing leaves the page. Chief's chat plays when it comes into view, and again each time its
 * tab is picked. The window is a picture to screen readers; each tab's panel says what it shows.
 */
export function ProductTour({ tone, className }: { tone: Tone; className?: string }) {
  const id = useId();
  const { system } = useDetectedSystem();
  const reduced = useReducedMotion();
  const [state, act] = useDemo();
  const [beat, setBeat] = useState(0);
  const [seen, setSeen] = useState(false);
  const windowRef = useRef<HTMLDivElement>(null);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    const el = windowRef.current;
    if (seen || !el) return;
    return whenSeen(el, () => setSeen(true));
  }, [seen]);

  const playing = state.screen === "chat" && state.botId === "chief";
  useEffect(() => {
    if (reduced || !playing || !seen || beat >= LAST_CHAT_BEAT) return;
    const timer = window.setTimeout(() => setBeat((b) => b + 1), BEAT_GAPS[beat]);
    return () => clearTimeout(timer);
  }, [reduced, playing, seen, beat]);

  const view = tabFor(state);
  const pick = (next: TourView) => {
    if (next === view) return;
    if (next === "chat" || next === "bot") {
      if (next === "chat") setBeat(0);
      act({ type: "open", screen: "chat", botId: "chief", panel: next === "bot" });
      if (next === "bot") act({ type: "panelTab", tab: "Details" });
      return;
    }
    act({ type: "open", screen: next });
  };
  const waiting = APPROVALS.filter((each) => !state.decided[each.id]).length;

  const onKeyDown = (event: KeyboardEvent) => {
    const at = TOUR.findIndex((stop) => stop.view === view);
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: TOUR.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    const index = (to + TOUR.length) % TOUR.length;
    pick(TOUR[index].view);
    tabs.current[index]?.focus();
  };

  const stop = TOUR.find((each) => each.view === view)!;
  return (
    <div className={className}>
      <div
        role="tablist"
        aria-label="BotDesk's screens"
        onKeyDown={onKeyDown}
        className="tour-tabs -mx-6 flex gap-1 overflow-x-auto px-6 pb-1 sm:mx-0 sm:flex-wrap sm:justify-center sm:px-0"
      >
        {TOUR.map(({ view: each, label, icon: Icon }, i) => (
          <button
            key={each}
            ref={(el) => {
              tabs.current[i] = el;
            }}
            type="button"
            role="tab"
            id={`${id}-${each}`}
            aria-selected={each === view}
            aria-controls={`${id}-panel`}
            tabIndex={each === view ? 0 : -1}
            onClick={() => pick(each)}
            className={cn(
              "site-press inline-flex h-10 shrink-0 cursor-pointer items-center gap-2 rounded-full px-4 text-[15px] font-medium whitespace-nowrap transition-colors duration-150",
              each === view ? TAB[tone].picked : TAB[tone].idle,
            )}
          >
            <Icon aria-hidden className="size-4" />
            {label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-${view}`} className="mt-6 sm:mt-8">
        <p className="sr-only">{stop.description}</p>
        <div
          ref={windowRef}
          aria-hidden
          className={cn("app-window flex h-[540px] flex-col overflow-hidden rounded-[14px] bg-background text-foreground md:h-[620px]", FRAME[tone])}
        >
          <TitleBar system={system} />
          <div className="flex min-h-0 flex-1">
            <WindowSidebar state={state} act={act} waiting={waiting} />
            <div key={state.screen === "chat" ? `chat-${state.botId}` : state.screen} className="flex min-w-0 flex-1 flex-col">
              {state.screen === "chat" && <ChatView state={state} act={act} beat={reduced ? LAST_CHAT_BEAT : beat} />}
              {state.screen === "approvals" && <ApprovalsView state={state} act={act} />}
              {state.screen === "routines" && <RoutinesView state={state} act={act} />}
              {state.screen === "apps" && <AppsView state={state} act={act} />}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
