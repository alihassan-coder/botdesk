"use client";

import { useEffect, useRef, useState } from "react";
import { BotCharacter, shapeForName, type CharacterHandle } from "@botdesk/characters";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import type { BotAvatarColor, BotStatus } from "@/data/types";
import { BOT_COLOR_HEX, BotAvatar, STATUS_MOOD } from "@/features/bots/bot-avatar";
import { BOT_STATUS } from "@/features/bots/bot-status";
import { ColorPicker } from "@/features/bots/color-picker";
import { CTA } from "./cta";

/** Names to try, each a job someone might hire a bot for. */
const NAMES = ["Invoice Chaser", "Standup Writer", "Lead Finder", "Support Triage", "Release Notes", "Calendar Keeper", "Churn Watcher"];
const STATUSES = Object.keys(BOT_STATUS) as BotStatus[];
/** What the bot says it is doing, for each status, in the little app preview. */
const DOING: Record<BotStatus, string> = {
  idle: "Waiting for its next task",
  working: "Working on 3 tasks",
  "waiting-approval": "Wants to send 2 emails",
  sleeping: "Next run tomorrow at 9 AM",
  error: "Lost access to Gmail",
};

/**
 * Make one: a name (which picks the shape, as in the app), a colour and a status. The big
 * character watches the pointer and cheers at every change; below it, the same bot as the app
 * draws it in a list and a chat. Nothing here is saved.
 */
export function MakerSection() {
  const [name, setName] = useState(NAMES[0]);
  const [color, setColor] = useState<BotAvatarColor>("amber");
  const [status, setStatus] = useState<BotStatus>("idle");
  const shown = name.trim() || "Your bot";
  const shape = shapeForName(shown);

  const character = useRef<CharacterHandle>(null);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    character.current?.react("happy");
  }, [shape, color]);

  const tryAnother = () => setName((current) => NAMES[(NAMES.indexOf(current) + 1) % NAMES.length]);

  return (
    <section aria-labelledby="maker-title" className="py-24 sm:py-32">
      <div className="mx-auto grid max-w-[1200px] items-center gap-x-12 gap-y-14 px-6 sm:px-8 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <h2 id="maker-title" className="site-heading">
            Every bot gets a face.
          </h2>
          <p className="site-body mt-6 max-w-[46ch] text-(--site-muted)">
            Its name picks its shape and you pick the colour. The face shows what it is doing, the same in every chat, list and
            approval.
          </p>

          <div className="mt-10 flex flex-col gap-7">
            <div>
              <Label htmlFor="maker-name" className="text-[15px] font-semibold">
                Name
              </Label>
              <div className="mt-2.5 flex gap-2">
                <Input
                  id="maker-name"
                  value={name}
                  maxLength={40}
                  autoComplete="off"
                  spellCheck={false}
                  onChange={(event) => setName(event.target.value)}
                  className="h-11 max-w-72 rounded-xl border-(--site-line) bg-(--site-ground) px-3.5 text-base"
                />
                <Button type="button" variant="outline" onClick={tryAnother} className={`${CTA.onGround.secondary} h-11 px-4 text-[15px]`}>
                  Try another name
                </Button>
              </div>
            </div>

            <div>
              <p className="text-[15px] font-semibold" id="maker-colour">
                Colour
              </p>
              <div className="mt-3">
                <ColorPicker value={color} onChange={setColor} />
              </div>
            </div>

            <div>
              <p className="text-[15px] font-semibold" id="maker-status">
                Status
              </p>
              <ToggleGroup
                type="single"
                aria-labelledby="maker-status"
                value={status}
                onValueChange={(value) => value && setStatus(value as BotStatus)}
                spacing={2}
                className="mt-3 flex-wrap justify-start"
              >
                {STATUSES.map((value) => (
                  <ToggleGroupItem
                    key={value}
                    value={value}
                    className="site-press h-9 rounded-full border border-(--site-line) px-3.5 text-[14px] data-[state=on]:border-(--site-ink) data-[state=on]:bg-(--site-ink) data-[state=on]:text-(--site-ground)"
                  >
                    {BOT_STATUS[value].label}
                  </ToggleGroupItem>
                ))}
              </ToggleGroup>
            </div>
          </div>
        </div>

        <div className="lg:col-span-7">
          {/* The stage: the bot standing big on its floor, then the same bot in the app. */}
          <div className="flex flex-col items-center rounded-[28px] bg-(--site-sunken) px-6 pt-14 pb-6 sm:px-10 sm:pt-16 sm:pb-10">
            <div className="flex w-full justify-center border-b border-(--site-line)">
              <BotCharacter
                ref={character}
                shape={shape}
                color={BOT_COLOR_HEX[color]}
                mood={STATUS_MOOD[status]}
                track
                reacts
                label={`${shown}, ${BOT_STATUS[status].label.toLowerCase()}`}
                className="block h-auto w-44 overflow-visible sm:w-60"
              />
            </div>

            <div className="site-panel mt-8 w-full max-w-md rounded-2xl border border-(--site-line) bg-(--site-panel) p-2 shadow-[0_24px_48px_-32px_rgb(14_14_20/0.3)]">
              <div className="flex items-center gap-3 rounded-xl px-3 py-2.5">
                <BotAvatar name={shown} color={color} status={status} size="md" />
                <div className="min-w-0">
                  <p className="truncate text-[15px] font-semibold">{shown}</p>
                  <p className="truncate text-[14px] text-(--site-muted)">{DOING[status]}</p>
                </div>
              </div>
              <div className="mx-3 border-t border-(--site-line)" />
              <div className="flex items-start gap-2.5 px-3 pt-3 pb-2.5">
                <BotAvatar name={shown} color={color} size="sm" className="mt-0.5" />
                <p className="text-[15px] leading-snug">
                  <span className="font-semibold">{shown}</span>{" "}
                  <span className="text-(--site-muted)">Hi! Tell me what you need and I&rsquo;ll get to work.</span>
                </p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
