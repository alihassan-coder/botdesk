"use client";

import { useReducer, useRef } from "react";
import type { CharacterHandle, Reaction } from "@botdesk/characters";
import { Check, Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PartCard } from "@/features/messages/part-card";
import { cn } from "@/lib/utils";
import { Desk } from "./desk";
import { TEAM } from "./team";
import { DRAFTS, GOAL, TRUST_START, trustMood, trustReducer, type TrustAction } from "./trust-story";

/** How Inbox Manager takes each answer. */
const REACTION: Record<TrustAction, Reaction> = { approve: "nod", change: "surprise", yes: "happy", "not-yet": "nod", never: "nod", "start-again": "hello" };

/** Inbox Manager, two yeses away from doing its drafts alone. The visitor is the boss. */
export function TrustDemo() {
  const [state, dispatch] = useReducer(trustReducer, TRUST_START);
  const bot = useRef<CharacterHandle>(null);
  const card = useRef<HTMLDivElement>(null);
  const { stage, row, note } = state;
  const draft = DRAFTS[state.draft % DRAFTS.length];

  function answer(action: TrustAction) {
    dispatch(action);
    bot.current?.react(REACTION[action]);
    // The button just pressed may be gone: stay in the card.
    card.current?.focus({ preventScroll: true });
  }

  return (
    <Desk
      bots={[{ bot: TEAM.inbox, mood: trustMood(stage), handle: bot }]}
      botsClassName="[--desk-bot:11rem] sm:[--desk-bot:17rem] lg:[--desk-bot:20rem]"
      panelClassName="desk-soft px-4 pt-9 pb-4 sm:px-8 sm:pt-12 sm:pb-8"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <h3 className="text-base font-semibold">Drafting an email</h3>
        <Record row={row} stage={stage} />
      </div>

      <PartCard ref={card} tabIndex={-1} role="group" aria-label="Draft an email" className="mt-3 max-w-none p-4 outline-none sm:p-5">
        {stage === "question" ? (
          <div className="site-swap">
            <p className="font-medium text-pretty">
              You&apos;ve approved my last 5 without changing one. May I draft an email without asking, also after I&apos;ve read an
              email or a web page?
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <Button className="site-press tap-target" onClick={() => answer("yes")}>Yes</Button>
              <Button variant="outline" className="site-press tap-target" onClick={() => answer("not-yet")}>Not yet</Button>
              <Button variant="ghost" className="site-press tap-target" onClick={() => answer("never")}>Never</Button>
            </div>
          </div>
        ) : (
          <div key={state.draft} className="site-swap">
            <p className="text-muted-foreground">
              {stage === "alone" ? "Saved in your Drafts without asking" : "Wants to save this in your Drafts"}
            </p>
            <p className="mt-1 text-base text-pretty">{draft.text}</p>
            <div className="mt-4 flex flex-wrap gap-2">
              <Button className="site-press tap-target" onClick={() => answer("approve")}>
                <Check /> {stage === "alone" ? "Looks good" : "Approve"}
              </Button>
              <Button variant="outline" className="site-press tap-target" onClick={() => answer("change")}>Change it</Button>
            </div>
          </div>
        )}
      </PartCard>

      <p role="status" className="mt-3 min-h-[1.5em] text-sm text-muted-foreground">{note}</p>

      <div className="mt-3 flex items-start gap-3 border-t pt-4 text-sm">
        <Lock className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
        <p className="text-pretty text-muted-foreground">
          <span className="font-medium text-foreground">Always asks, whatever its record:</span> sending email, spending money, deleting
          for good, sign-ins, and clicking on websites.
        </p>
      </div>
    </Desk>
  );
}

/** "3 of 5 approved" with its five dots, or what it has become. */
function Record({ row, stage }: { row: number; stage: string }) {
  if (stage === "alone") return <p className="text-sm font-medium text-success">By itself since today</p>;
  if (stage === "never") return <p className="text-sm text-muted-foreground">You said never</p>;
  return (
    <p className="flex items-center gap-2.5 text-sm text-muted-foreground">
      <span aria-hidden className="flex gap-1">
        {Array.from({ length: GOAL }, (_, i) => (
          <span key={i} className={cn("size-2.5 rounded-full transition-colors duration-200", i < row ? "bg-brand" : "bg-foreground/15")} />
        ))}
      </span>
      {row} of {GOAL} approved
    </p>
  );
}
