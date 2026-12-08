"use client";

import { useEffect, useId, useRef, useState } from "react";
import { BotCharacter } from "@botdesk/characters";
import { Check, PencilLine, Send, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Field, FieldLabel } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { MOOD_LABEL, TEAM } from "./team";

type Status = "pending" | "editing" | "approved" | "edited" | "denied";

const TO = "vicky@globex.example";
const SUBJECT = "Re: Thursday call";
const BODY = "Hi Vicky,\n\nThursday at 3 PM works. I've attached our pricing sheet so we can go through it together.\n\nBest,\nAli";

const DECIDED: Partial<Record<Status, { icon: React.ReactNode; text: string; bot: string }>> = {
  approved: { icon: <Check className="size-4 text-success" />, text: "Approved by you. Inbox Manager sent the reply.", bot: "Reply sent" },
  edited: { icon: <PencilLine className="size-4 text-success" />, text: "Edited and approved by you. Inbox Manager sent your version.", bot: "Reply sent" },
  denied: { icon: <X className="size-4 text-destructive" />, text: "Denied by you. Nothing was sent.", bot: "Kept the reply as a draft" },
};

/**
 * The app's approval card, large and working: approve it, change it, or say no. Nothing here
 * sends anything; "Ask again" puts the card back. Notes beside it say what each part is for.
 */
export function ApprovalDemo() {
  const [status, setStatus] = useState<Status>("pending");
  const [body, setBody] = useState(BODY);
  const [draft, setDraft] = useState(BODY);
  const ids = useId();
  const focusNext = useRef<"editor" | "edit" | "decision" | "approve" | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const decided = DECIDED[status];

  // After each change the control you used is gone; focus moves to what replaced it.
  useEffect(() => {
    const target = focusNext.current;
    if (!target) return;
    focusNext.current = null;
    const el = root.current?.querySelector<HTMLElement>(`[data-focus="${target}"]`);
    el?.focus();
    // In the editor, the caret goes to the end of the email, where a change usually starts.
    if (el instanceof HTMLTextAreaElement) el.setSelectionRange(el.value.length, el.value.length);
  });

  function go(next: Status, focus: typeof focusNext.current) {
    focusNext.current = focus;
    setStatus(next);
  }

  return (
    <div ref={root}>
      <div className="mb-5 flex items-center gap-3.5">
        <BotCharacter
          shape={TEAM.inbox.shape}
          color={TEAM.inbox.color}
          mood={decided ? (status === "denied" ? "ready" : "done") : "approval"}
          track
          reacts
          className="block size-14 shrink-0 overflow-visible"
        />
        <div>
          <p className="text-[17px] leading-tight font-semibold">{TEAM.inbox.name}</p>
          <p className="mt-0.5 text-[15px] text-(--site-muted)">{decided?.bot ?? MOOD_LABEL.approval}</p>
        </div>
      </div>

      <div className="grid gap-x-14 lg:grid-cols-[minmax(0,1fr)_minmax(0,260px)]">
        <div
          role="group"
          aria-label="Approval: Send reply to Vicky (Globex)"
          className={cn(
            "rounded-2xl border bg-card p-5 font-sans text-[15px] text-card-foreground shadow-[0_24px_48px_-28px_rgb(14_14_20/0.35)] sm:p-6 lg:row-span-3 lg:grid lg:grid-rows-subgrid",
            !decided && "border-brand/40 ring-4 ring-brand/5",
          )}
        >
          <div>
            <p className="mb-1.5 flex items-center gap-1.5 text-[13px] font-medium text-brand">
              <Send className="size-3.5" aria-hidden /> Sends outside your org
            </p>
            <p className="text-base font-medium">Send reply to Vicky (Globex)</p>
            <p className="mt-0.5 text-muted-foreground">Confirms the Thursday call and attaches the pricing sheet.</p>
            <p className="mt-1.5 text-[13px] text-muted-foreground">Asked because the bot is set to &ldquo;Ask before acting&rdquo;.</p>
          </div>

          {status === "editing" ? (
            <form
              className="mt-4 flex flex-col gap-3 lg:row-span-2"
              onSubmit={(e) => {
                e.preventDefault();
                setBody(draft);
                go("edited", "decision");
              }}
            >
              <Field>
                <FieldLabel htmlFor={`${ids}-body`}>Body</FieldLabel>
                <Textarea id={`${ids}-body`} data-focus="editor" rows={7} value={draft} onChange={(e) => setDraft(e.target.value)} />
              </Field>
              <div className="flex flex-wrap gap-2">
                <Button type="submit" size="lg" className="site-press" disabled={!draft.trim()}>
                  Approve edited version
                </Button>
                <Button type="button" size="lg" variant="ghost" className="site-press" onClick={() => go("pending", "edit")}>
                  Cancel
                </Button>
              </div>
            </form>
          ) : (
            <>
              <dl className="mt-4 flex flex-col gap-2 rounded-xl bg-muted/60 p-3.5 text-sm">
                {[
                  ["To", TO],
                  ["Subject", SUBJECT],
                  ["Body", body],
                ].map(([label, value]) => (
                  <div key={label} className="grid gap-0.5 sm:grid-cols-[72px_1fr] sm:gap-3">
                    <dt className="text-muted-foreground">{label}</dt>
                    <dd className="break-words whitespace-pre-wrap">{value}</dd>
                  </div>
                ))}
              </dl>
              <div className="mt-4" aria-live="polite" aria-atomic="true">
                {decided ? (
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                    <p data-focus="decision" tabIndex={-1} className="flex items-center gap-1.5 outline-none">
                      {decided.icon} {decided.text}
                    </p>
                    <button
                      type="button"
                      onClick={() => {
                        setBody(BODY);
                        setDraft(BODY);
                        go("pending", "approve");
                      }}
                      className="tap-target text-sm font-medium text-muted-foreground underline hover:text-foreground"
                    >
                      Ask again
                    </button>
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    <Button size="lg" data-focus="approve" className="site-press tap-target" onClick={() => go("approved", "decision")}>
                      <Check /> Approve
                    </Button>
                    <Button size="lg" variant="outline" data-focus="edit" className="site-press tap-target" onClick={() => go("editing", "editor")}>
                      Edit
                    </Button>
                    <Button size="lg" variant="ghost" className="site-press tap-target" onClick={() => go("denied", "decision")}>
                      Deny
                    </Button>
                  </div>
                )}
              </div>
            </>
          )}
        </div>

        <ul className="mt-6 flex flex-col gap-3 text-[16px] text-(--site-muted) lg:row-span-3 lg:mt-0 lg:grid lg:grid-rows-subgrid lg:gap-0">
          {["Why it asked: sending email counts as risky.", "The exact email, word for word.", "Change it, then send. Or say no."].map((note) => (
            <li key={note} className="relative pl-5 lg:self-center lg:pl-0">
              <span aria-hidden className="absolute top-[0.62em] left-0 size-1.5 rounded-full bg-(--site-accent) lg:top-[0.68em] lg:-left-14" />
              <span aria-hidden className="absolute top-[calc(0.68em+2.5px)] -left-12 hidden h-px w-10 bg-(--site-line) lg:block" />
              {note}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
