"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { RotateCcw } from "lucide-react";
import type { CharacterHandle } from "@botdesk/characters";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { At, ChatRow, Said, YouSaid } from "./chat-row";
import { CheckIn } from "./check-in";
import { Desk } from "./desk";
import { EmailCard } from "./email-card";
import { EXPENSES_RECEIPT, HEARD, INBOX_RECEIPT, isOver, moodsAt, STEP } from "./job-story";
import { TEAM } from "./team";
import { Thinking } from "./thinking";
import { useJobStory } from "./use-job-story";
import { useReducedMotion } from "./use-reduced-motion";

const BOT = "[--desk-bot:8.75rem] sm:[--desk-bot:12rem] lg:[--desk-bot:13rem] xl:[--desk-bot:16.5rem]";

/**
 * One job from question to receipt, on the desk of the two bots doing it. The page opens on the
 * finished job with its receipt just coming in; the button plays all of it, and then the approval
 * waits for the visitor's own yes or no. `children` are the hero's words, beside the bots.
 */
export function JobScene({ children }: { children: ReactNode }) {
  const { step, decision, plays, play, decide } = useJobStory();
  const calm = useReducedMotion();
  const top = useRef<HTMLDivElement>(null);
  const decided = useRef<HTMLParagraphElement>(null);
  const inbox = useRef<CharacterHandle>(null);
  const moods = moodsAt(step, decision);
  const denied = decision === "denied";

  // Its buttons are gone once you've decided: the focus goes to the line that took their place.
  useEffect(() => {
    if (step === STEP.decided) decided.current?.focus({ preventScroll: true });
  }, [step]);

  // The receipt has arrived.
  useEffect(() => {
    if (step !== STEP.checked || calm) return;
    const timer = setTimeout(() => inbox.current?.react("nod"), 1500);
    return () => clearTimeout(timer);
  }, [step, plays, calm]);

  function start() {
    play();
    top.current?.scrollIntoView?.({ block: "start", behavior: calm ? "auto" : "smooth" });
  }

  return (
    <div ref={top} className="relative scroll-mt-24">
      <Desk
        beside={children}
        bots={[
          { bot: TEAM.expenses, mood: moods.expenses, className: BOT },
          { bot: TEAM.inbox, mood: moods.inbox, handle: inbox, className: BOT },
        ]}
        className="desk-hero"
        panelClassName="px-4 pt-8 sm:px-8 sm:pt-9"
      >
        <p className="sr-only" aria-live="polite">
          {plays > 0 && HEARD[step]}
        </p>
        <div className="grid gap-x-10 gap-y-6 lg:grid-cols-2">
          <div className="flex flex-col gap-5 lg:pb-32">
            <YouSaid>Does the Globex invoice match what we agreed? If not, tell Vicky.</YouSaid>
            <Part shown={step >= STEP.reading}>
              <ChatRow from={TEAM.expenses}>
                <Part shown={step >= STEP.found} instead={<Thinking />}>
                  <Said>
                    No. They billed 12 seats, and we agreed on 10. That&apos;s $80 too much. <At>inbox</At>, please ask Vicky for a
                    corrected one.
                  </Said>
                  <CheckIn key={`${plays}-${step >= STEP.found}`} receipt={EXPENSES_RECEIPT} arriving={plays > 0 && step >= STEP.found} />
                </Part>
              </ChatRow>
            </Part>
          </div>
          <Part shown={step >= STEP.writing}>
            <ChatRow from={TEAM.inbox}>
              <Part shown={step >= STEP.asking} instead={<Thinking />}>
                <EmailCard decision={decision} onDecide={decide} decisionRef={decided} />
              </Part>
              <Part shown={step >= STEP.answered}>
                <Said>{denied ? "Okay, I didn't send it. Tell me what to change." : "Sent. Once the new invoice is here, you'll have 30 days to pay."}</Said>
                {/* The paper hangs off the desk. With nothing sent there's no receipt, but its place stays. */}
                <div inert={denied} className={cn("mt-1 -mb-12 max-sm:-ml-8 lg:-mb-20", denied && "invisible")}>
                  <CheckIn key={`${plays}-${step >= STEP.answered}`} receipt={INBOX_RECEIPT} arriving={step >= STEP.answered} paper />
                </div>
              </Part>
            </ChatRow>
          </Part>
        </div>
      </Desk>
      {/* On the field below the paper, and on a wide screen on the desk, next to it. */}
      <div className="flex flex-col items-start gap-4 pt-18 text-(--site-field-muted) max-sm:px-2 lg:absolute lg:bottom-8 lg:left-8 lg:z-2 lg:w-[calc(50%-3.25rem)] lg:pt-0 lg:text-(--site-muted)">
        <Button
          variant="outline"
          onClick={start}
          className="site-press h-11 rounded-full border-white/45 bg-transparent px-5 text-[15px] font-semibold text-white hover:bg-white/10 hover:text-white lg:border-(--site-line) lg:text-(--site-ink) lg:hover:bg-(--site-sunken) lg:hover:text-(--site-ink) dark:bg-transparent"
        >
          <RotateCcw /> {plays === 0 || isOver(step, decision) ? "Play it from the start" : "Start again"}
        </Button>
        <p className="max-w-[46ch] text-[15px] text-pretty">
          A sample job with made-up names. The messages, the approval and the receipt are how the app shows them.
        </p>
      </div>
    </div>
  );
}

/** One thing that happens in the chat. It keeps its place from the start, so nothing below ever jumps. */
function Part({ shown, instead, children }: { shown: boolean; instead?: ReactNode; children: ReactNode }) {
  return (
    <div className="relative">
      {!shown && instead && <div className="absolute inset-x-0 top-0">{instead}</div>}
      <div data-shown={shown || undefined} inert={!shown} className="job-part flex flex-col gap-2.5">
        {children}
      </div>
    </div>
  );
}
