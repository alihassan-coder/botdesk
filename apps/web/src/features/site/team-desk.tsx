"use client";

import { useEffect, useId, useRef } from "react";
import type { CharacterHandle, Mood } from "@botdesk/characters";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { TaskStatus } from "@/data/types";
import { TaskStatusBadge } from "@/features/messages/task-status-badge";
import { cn } from "@/lib/utils";
import { At, ChatRow, Said, YouSaid } from "./chat-row";
import { Desk } from "./desk";
import { TEAM, type SiteBot } from "./team";
import { NAMES, nameYourBot, useYourBot } from "./your-bot";

/* Five bots don't fit on a phone's desk: there it's Chief, one teammate and yours. */
const TASKS: { bot: SiteBot; mood: Mood; task: string; status: TaskStatus; hidden?: string }[] = [
  { bot: TEAM.researcher, mood: "done", task: "Compare our prices with two rivals", status: "done", hidden: "max-sm:hidden" },
  { bot: TEAM.bugs, mood: "thinking", task: "Find out why the welcome email is late", status: "working" },
  { bot: TEAM.sales, mood: "ready", task: "Write to the 12 people who asked first", status: "queued", hidden: "max-lg:hidden" },
];

const SIZE = "[--desk-bot:5.75rem] sm:[--desk-bot:6.25rem] lg:[--desk-bot:9.5rem]";
const CHIEF = "[--desk-bot:6.5rem] sm:[--desk-bot:8rem] lg:[--desk-bot:12rem]";

/** Chief, three teammates and the bot the visitor names, whose name picks its shape as in the app. */
export function TeamDesk() {
  const { typed, bot: yours } = useYourBot();
  const newest = useRef<CharacterHandle>(null);
  const first = useRef(true);
  const id = useId();

  // It turns up as its new self, pleased about it. Not on the page's first look.
  useEffect(() => {
    if (first.current) first.current = false;
    else newest.current?.react("happy");
  }, [yours.shape]);

  return (
    <Desk
      className="desk-team mt-14 sm:mt-20"
      bots={[
        { bot: TEAM.chief, mood: "ready", className: CHIEF },
        ...TASKS.map(({ bot, mood, hidden }) => ({ bot, mood, className: cn(SIZE, hidden) })),
        { id: "yours", bot: yours, mood: "ready", handle: newest, className: SIZE },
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
        <Label htmlFor={id} className="text-2xl leading-tight font-semibold tracking-tight">
          Name one of your own
        </Label>
        <p className="mt-2 text-base text-pretty text-muted-foreground">Its name decides its shape. Look at the desk while you type.</p>
        <div className="mt-5 flex flex-wrap gap-2.5">
          <Input
            id={id}
            value={typed}
            maxLength={18}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => nameYourBot(event.target.value)}
            className="h-13 min-w-0 flex-1 basis-48 rounded-xl px-4 text-lg md:text-lg"
          />
          <Button
            variant="outline"
            className="site-press h-13 rounded-xl px-4 text-base"
            onClick={() => nameYourBot(NAMES[(NAMES.indexOf(typed) + 1) % NAMES.length])}
          >
            Another name
          </Button>
        </div>
        <p className="mt-6 text-base text-pretty text-muted-foreground">
          In the app you then say what it should do, in a few sentences. Or hire one that&apos;s ready: Chief hands out work,
          Researcher reads up, Inbox Zero sorts your email and Coder writes code.
        </p>
      </div>
    </Desk>
  );
}
