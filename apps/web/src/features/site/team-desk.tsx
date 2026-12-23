"use client";

import { useEffect, useId, useRef, useState } from "react";
import { PALETTE, shapeForName, type CharacterHandle, type Mood } from "@botdesk/characters";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { TaskStatus } from "@/data/types";
import { TaskStatusBadge } from "@/features/messages/task-status-badge";
import { cn } from "@/lib/utils";
import { At, ChatRow, Said, YouSaid } from "./chat-row";
import { Desk } from "./desk";
import { TEAM, type SiteBot } from "./team";

/* Five bots don't fit on a phone's desk: there it's Chief, one teammate and yours. */
const TASKS: { bot: SiteBot; mood: Mood; task: string; status: TaskStatus; hidden?: string }[] = [
  { bot: TEAM.researcher, mood: "done", task: "Compare our prices with two rivals", status: "done", hidden: "max-sm:hidden" },
  { bot: TEAM.bugs, mood: "working", task: "Find out why the welcome email is late", status: "working" },
  { bot: TEAM.sales, mood: "ready", task: "Write to the 12 people who asked first", status: "queued", hidden: "max-lg:hidden" },
];

/** Names to try, each a job someone might give a bot. */
const NAMES = ["Invoice Chaser", "Meeting Notes", "Lead Finder", "Trip Planner", "Support Desk", "Shift Planner"];

const SIZE = "[--desk-bot:5.75rem] sm:[--desk-bot:6.25rem] lg:[--desk-bot:9.5rem]";
const CHIEF = "[--desk-bot:6.5rem] sm:[--desk-bot:8rem] lg:[--desk-bot:12rem]";

/** Chief, three teammates and the bot the visitor names, whose name picks its shape as in the app. */
export function TeamDesk() {
  const [name, setName] = useState(NAMES[0]);
  const shown = name.trim() || "Your bot";
  const shape = shapeForName(shown);
  const newest = useRef<CharacterHandle>(null);
  const first = useRef(true);
  const id = useId();

  // It turns up as its new self, pleased about it. Not on the page's first look.
  useEffect(() => {
    if (first.current) first.current = false;
    else newest.current?.react("happy");
  }, [shape]);

  return (
    <Desk
      className="desk-team mt-14 sm:mt-20"
      bots={[
        { bot: TEAM.chief, mood: "ready", className: CHIEF },
        ...TASKS.map(({ bot, mood, hidden }) => ({ bot, mood, className: cn(SIZE, hidden) })),
        { bot: { name: shown, role: "", shape, color: PALETTE.lilac.hex }, mood: "ready", handle: newest, className: SIZE, id: "newest" },
      ]}
      panelClassName="grid gap-x-12 gap-y-8 px-4 pt-10 pb-5 sm:px-8 sm:pt-12 sm:pb-8 lg:grid-cols-12"
    >
      <div className="flex flex-col gap-5 lg:col-span-7">
        <ChatRow from="Sara">
          <Said>
            We open on Thursday. <At>chief</At>, what&apos;s left?
          </Said>
        </ChatRow>
        <ChatRow from={TEAM.chief}>
          <Said>Three things for us, and I&apos;ve handed them out. The photos need a person.</Said>
          <ul className="max-w-[560px] divide-y rounded-2xl border bg-card text-sm">
            {TASKS.map(({ bot, task, status }) => (
              <li key={bot.name} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 px-3.5 py-2.5">
                <span className="min-w-0 flex-1 basis-52">
                  <span className="font-medium">{bot.name}</span>
                  <span className="block text-pretty text-muted-foreground">{task}</span>
                </span>
                <TaskStatusBadge status={status} />
              </li>
            ))}
          </ul>
        </ChatRow>
        <YouSaid>I&apos;ll take the photos.</YouSaid>
      </div>

      <div className="border-t pt-6 lg:col-span-5 lg:border-t-0 lg:border-l lg:pt-0 lg:pl-10">
        <Label htmlFor={id} className="text-base font-semibold">
          Name one of your own
        </Label>
        <p className="mt-1 text-sm text-pretty text-muted-foreground">Its name decides its shape. Look at the desk.</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <Input
            id={id}
            value={name}
            maxLength={18}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => setName(event.target.value)}
            className="h-11 min-w-0 flex-1 basis-44 rounded-xl px-3.5 text-base md:text-base"
          />
          <Button
            variant="outline"
            className="site-press h-11 rounded-xl px-4"
            onClick={() => setName((now) => NAMES[(NAMES.indexOf(now) + 1) % NAMES.length])}
          >
            Another name
          </Button>
        </div>
        <p className="mt-5 text-sm text-pretty text-muted-foreground">
          In the app you then say what it should do, in a few sentences. Or hire one that&apos;s ready: Chief hands out work,
          Researcher reads up, Inbox Zero sorts your email and Coder writes code.
        </p>
      </div>
    </Desk>
  );
}
