"use client";

import { useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { describeCron, describeSchedule, fromCron, isCronLine, isTime, toCron, type Schedule } from "@/lib/schedule";
import { actions, useBots, useIsDemo } from "@/data/store";
import type { Offer, Routine } from "@/data/types";
import { BotAvatar } from "@/features/bots/bot-avatar";
import { API_KINDS, DEMO_KINDS, SchedulePicker } from "./schedule-picker";
import { StepsEditor } from "./steps-editor";

const noSubscribe = () => () => {};
/** The browser's time zone, known only in the browser (the server renders without it). */
const useBrowserTimeZone = () =>
  useSyncExternalStore(noSubscribe, () => Intl.DateTimeFormat().resolvedOptions().timeZone, () => undefined);

/** A new routine's starting bot and words, e.g. from `/routine check my inbox` in a chat, or a finished job's "Make this a routine". */
export interface RoutinePrefill {
  botId?: string;
  name?: string;
  instructions?: string;
}

/**
 * Create or edit a routine. On the API: who runs it, what to do (in plain words) and when (a
 * preset or a cron line, in your time zone). The demo also keeps a step list. `offer`: what a bot offers to do by
 * itself (ADR 0065); saving is a yes to that bot, so who runs it is settled. `backTo`: where saving and Cancel lead.
 */
export function RoutineForm({ routine, prefill, offer, backTo = "/routines" }: { routine?: Routine; prefill?: RoutinePrefill; offer?: Offer; backTo?: string }) {
  const router = useRouter();
  const isDemo = useIsDemo();
  const bots = useBots();
  const browserZone = useBrowserTimeZone();
  const [name, setName] = useState(routine?.name ?? offer?.name ?? prefill?.name ?? "");
  const [botId, setBotId] = useState(routine?.botId || offer?.botId || prefill?.botId || bots[0]?.id || "");
  const [description, setDescription] = useState(routine?.description ?? offer?.words ?? prefill?.instructions ?? "");
  const cron = routine?.cron ?? offer?.cron;
  const [schedule, setSchedule] = useState<Schedule>(cron ? fromCron(cron) : { kind: "weekdays", time: "09:00" });
  const [steps, setSteps] = useState(routine?.steps.length ? routine.steps : [offer?.words ?? ""]);
  const [enabled, setEnabled] = useState(routine?.enabled ?? true);
  const [showErrors, setShowErrors] = useState(false);
  const [saving, setSaving] = useState(false);

  const timeZone = routine?.timezone ?? offer?.timezone ?? browserZone;
  const cleanSteps = steps.map((s) => s.trim()).filter(Boolean);
  const bot = bots.find((b) => b.id === botId);
  const missing = {
    name: !name.trim(),
    bot: !bot,
    steps: isDemo && cleanSteps.length === 0,
    what: !isDemo && !description.trim(),
    cron: schedule.kind === "cron" && !isCronLine(schedule.cron),
    time: "time" in schedule && !isTime(schedule.time),
  };
  /** aria-invalid and aria-describedby for a field whose error shows. */
  const errorOn = (field: keyof typeof missing, id: string) =>
    showErrors && missing[field] ? { "aria-invalid": true, "aria-describedby": id } : {};

  async function save() {
    if (!bot || Object.values(missing).some(Boolean)) return setShowErrors(true);
    const input = {
      botId: bot.id, name: name.trim(), description: description.trim(),
      schedule: schedule.kind === "cron" ? describeCron(schedule.cron) : describeSchedule(schedule),
      steps: isDemo ? cleanSteps : [], enabled,
      ...(isDemo ? {} : { cron: toCron(schedule), timezone: timeZone }),
    };
    setSaving(true);
    const result = routine ? await actions.updateRoutine(routine.id, input)
      : offer ? await actions.answerOffer(offer.id, "yes", { changed: input })
      : await actions.createRoutine(input);
    setSaving(false);
    if (!result.ok) return void toast.error(result.error);
    toast.success(routine ? `“${input.name}” saved.` : `“${input.name}” saved. ${bot.name} will run it ${input.schedule.toLowerCase()}.`);
    router.push(backTo);
  }

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
      className="mx-auto flex max-w-2xl flex-col gap-8 p-4 md:p-8"
    >
      <div>
        <h2 className="text-2xl font-semibold tracking-tight">{routine ? "Edit routine" : "Create a routine"}</h2>
        <p className="mt-1 text-sm text-muted-foreground">A job a bot does again and again. It still asks before anything risky, every time.</p>
      </div>

      <FieldGroup>
        <Field data-invalid={showErrors && missing.name}>
          <FieldLabel htmlFor="routine-name">Name</FieldLabel>
          <Input
            id="routine-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Friday expense report"
            {...errorOn("name", "routine-name-error")}
          />
          {showErrors && missing.name && <FieldError id="routine-name-error">Give the routine a name.</FieldError>}
        </Field>
        <Field data-invalid={showErrors && missing.bot}>
          <FieldLabel htmlFor="routine-bot">Who runs it</FieldLabel>
          <Select value={botId} onValueChange={setBotId} disabled={offer !== undefined}>
            <SelectTrigger id="routine-bot" className="w-full"><SelectValue placeholder="Pick a bot" /></SelectTrigger>
            <SelectContent>
              {bots.map((b) => (
                <SelectItem key={b.id} value={b.id}>
                  <BotAvatar name={b.name} color={b.avatarColor} size="sm" /> {b.name} <span className="text-muted-foreground">· {b.role}</span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {showErrors && missing.bot && (
            <FieldError>
              Routines need a bot to run them. <Link href="/bots/new" className="underline">Create a bot</Link> first.
            </FieldError>
          )}
        </Field>
        <Field data-invalid={showErrors && missing.what}>
          <FieldLabel htmlFor="routine-description">{isDemo ? "What it does" : "What to do"}</FieldLabel>
          {!isDemo && <FieldDescription id="routine-description-help">The bot reads this each time, in your chat with it, and replies there.</FieldDescription>}
          <Textarea
            id="routine-description" value={description} onChange={(e) => setDescription(e.target.value)} rows={isDemo ? 2 : 4}
            aria-invalid={showErrors && missing.what ? true : undefined}
            aria-describedby={[!isDemo && "routine-description-help", showErrors && missing.what && "routine-description-error"].filter(Boolean).join(" ") || undefined}
            placeholder={isDemo ? "One sentence, so the team knows what this is." : "e.g. Sum up yesterday's support emails and list anything urgent."}
          />
          {showErrors && missing.what && <FieldError id="routine-description-error">Say what the bot should do.</FieldError>}
        </Field>
        {/* These labels name a group of controls, not one input, so the group points at them. */}
        <Field aria-labelledby="routine-when" data-invalid={showErrors && (missing.cron || missing.time)}>
          <FieldLabel id="routine-when">When</FieldLabel>
          <SchedulePicker
            value={schedule} onChange={setSchedule} kinds={isDemo ? DEMO_KINDS : API_KINDS} timeZone={isDemo ? undefined : timeZone}
            invalid={showErrors && (missing.cron || missing.time)} errorId="routine-when-error"
          />
          {showErrors && missing.cron && <FieldError id="routine-when-error">A cron line has 5 parts: minute hour day month weekday.</FieldError>}
          {showErrors && missing.time && <FieldError id="routine-when-error">Pick a time.</FieldError>}
        </Field>
        {isDemo && (
          <Field data-invalid={showErrors && missing.steps} aria-labelledby="routine-steps">
            <FieldLabel id="routine-steps">Steps</FieldLabel>
            <FieldDescription>In order. Plain words are fine; the bot works out the details.</FieldDescription>
            <StepsEditor steps={steps} onChange={setSteps} />
            {showErrors && missing.steps && <FieldError>Add at least one step.</FieldError>}
          </Field>
        )}
        <Field orientation="horizontal">
          <Switch id="routine-enabled" checked={enabled} onCheckedChange={setEnabled} />
          <FieldLabel htmlFor="routine-enabled">{routine ? "Running on its schedule" : "Start running right away"}</FieldLabel>
        </Field>
      </FieldGroup>

      <div className="flex gap-2 border-t pt-6">
        <Button type="submit" disabled={saving}>Save routine</Button>
        <Button asChild variant="ghost">
          <Link href={backTo}>Cancel</Link>
        </Button>
      </div>
    </form>
  );
}
