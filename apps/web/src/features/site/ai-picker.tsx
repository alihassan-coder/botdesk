"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import type { CharacterHandle } from "@botdesk/characters";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { DesktopRelease } from "@/lib/desktop-release";
import { AI_CHOICES, type AiChoice } from "./ai-choices";
import { CTA } from "./cta";
import { Desk } from "./desk";
import { DownloadButton } from "./download-button";
import { LINKS } from "./links";
import { TEAM } from "./team";
import { TryDemoButton } from "./try-demo-button";

/** Black when picked, like the app's own choices; a pill like the page's buttons. */
const PILL =
  "site-press h-12 flex-none rounded-full border border-(--site-line) px-5 text-[17px] font-semibold text-(--site-ink) after:hidden hover:bg-(--site-sunken) data-active:border-(--site-ink) data-active:bg-(--site-ink) data-active:text-(--site-ground) data-active:shadow-none dark:text-(--site-ink) dark:data-active:border-(--site-ink) dark:data-active:bg-(--site-ink) dark:data-active:text-(--site-ground)";

/**
 * Pick what you have; read what to do, what you pay and when it works; take the next step. Chief
 * needs an AI to think with: with nothing yet, it's asleep.
 */
export function AiPicker({ release }: { release: DesktopRelease | null }) {
  const [id, setId] = useState(AI_CHOICES[0].id);
  const chief = useRef<CharacterHandle>(null);

  return (
    <Tabs
      value={id}
      onValueChange={(next) => {
        setId(next);
        if (next !== "nothing") chief.current?.react("happy");
      }}
      className="mt-10 block sm:mt-12"
    >
      <Desk
        className="desk-hero"
        beside={
          <div className="max-w-[42rem] pb-8 max-sm:px-2 lg:pb-12">
            <h3 id="ai-have" className="text-2xl font-bold tracking-[-0.02em]">
              What do you have?
            </h3>
            <TabsList
              aria-labelledby="ai-have"
              className="mt-4 h-auto flex-wrap justify-start gap-2.5 bg-transparent p-0 group-data-horizontal/tabs:h-auto"
            >
              {AI_CHOICES.map((choice) => (
                <TabsTrigger key={choice.id} value={choice.id} className={PILL}>
                  {choice.name}
                </TabsTrigger>
              ))}
            </TabsList>
          </div>
        }
        bots={[{ bot: TEAM.chief, mood: id === "nothing" ? "sleeping" : "ready", handle: chief }]}
        botsClassName="[--desk-bot:9rem] sm:[--desk-bot:14rem] lg:[--desk-bot:16rem]"
        panelClassName="desk-soft site-voice px-5 pt-10 pb-8 sm:px-10 sm:pt-12 sm:pb-10"
      >
        {AI_CHOICES.map((choice) => (
          <TabsContent key={choice.id} value={choice.id} className="site-swap grid gap-x-14 gap-y-10 text-[17px] lg:grid-cols-12">
            <dl className="divide-y divide-(--site-line) lg:col-span-7">
              <Fact term="What you do">{choice.setUp}</Fact>
              <Fact term="What you pay">{choice.cost}</Fact>
              <Fact term="When it works">{choice.when}</Fact>
            </dl>
            <div className="lg:col-span-5 lg:pt-1">
              <NextStep next={choice.next} release={release} />
            </div>
          </TabsContent>
        ))}
      </Desk>
    </Tabs>
  );
}

function Fact({ term, children }: { term: string; children: string }) {
  return (
    <div className="grid gap-x-8 gap-y-1 py-5 first:pt-0 last:pb-0 sm:grid-cols-[9.5rem_1fr]">
      <dt className="font-semibold">{term}</dt>
      <dd className="leading-relaxed text-pretty text-(--site-muted)">{children}</dd>
    </div>
  );
}

function NextStep({ next, release }: { next: AiChoice["next"]; release: DesktopRelease | null }) {
  if (next === "demo") return <TryDemoButton className={CTA.onGround.primary} />;
  if (next === "sign-up") {
    return (
      <Button asChild className={CTA.onGround.primary}>
        <Link href={LINKS.signUp}>Create an account</Link>
      </Button>
    );
  }
  return (
    <>
      <DownloadButton release={release} tone="onGround" downloadsPath={LINKS.downloads} />
      <Link href={LINKS.downloads} className="site-underline inline-flex min-h-11 items-center font-medium">
        Every system, and how to install it
      </Link>
    </>
  );
}
