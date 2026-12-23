"use client";

import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { DesktopRelease } from "@/lib/desktop-release";
import { AI_CHOICES, type AiChoice } from "./ai-choices";
import { CTA } from "./cta";
import { DownloadButton } from "./download-button";
import { LINKS } from "./links";
import { TryDemoButton } from "./try-demo-button";

/** Pick what you have; read what to do, what you pay and when it works; take the next step. */
export function AiPicker({ release }: { release: DesktopRelease | null }) {
  return (
    <Tabs defaultValue={AI_CHOICES[0].id} className="mt-12 gap-10 sm:mt-16">
      <TabsList
        aria-label="What do you have?"
        className="h-auto w-full flex-wrap justify-start gap-2.5 bg-transparent p-0 group-data-horizontal/tabs:h-auto"
      >
        {AI_CHOICES.map(({ id, name }) => (
          <TabsTrigger
            key={id}
            value={id}
            className="site-press h-12 flex-none rounded-full border border-(--site-line) px-5 text-[17px] font-semibold text-(--site-ink) after:hidden hover:bg-(--site-sunken) data-active:border-(--site-ink) data-active:bg-(--site-ink) data-active:text-(--site-ground) data-active:shadow-none dark:text-(--site-ink) dark:data-active:border-(--site-ink) dark:data-active:bg-(--site-ink) dark:data-active:text-(--site-ground)"
          >
            {name}
          </TabsTrigger>
        ))}
      </TabsList>
      {AI_CHOICES.map((choice) => (
        <TabsContent key={choice.id} value={choice.id} className="site-swap rounded-[24px] bg-(--site-sunken) p-6 text-base sm:p-10">
          <dl className="grid gap-x-12 gap-y-8 lg:grid-cols-12">
            <Fact term="What you do" className="lg:col-span-5">{choice.setUp}</Fact>
            <Fact term="What you pay" className="lg:col-span-4">{choice.cost}</Fact>
            <Fact term="When it works" className="lg:col-span-3">{choice.when}</Fact>
          </dl>
          <div className="mt-9">
            <NextStep next={choice.next} release={release} />
          </div>
        </TabsContent>
      ))}
    </Tabs>
  );
}

function Fact({ term, className, children }: { term: string; className?: string; children: string }) {
  return (
    <div className={className}>
      <dt className="text-[21px] font-bold tracking-[-0.02em]">{term}</dt>
      <dd className="mt-2 text-[17px] leading-relaxed text-pretty text-(--site-muted)">{children}</dd>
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
      <Link href={LINKS.downloads} className="site-underline inline-flex min-h-11 items-center text-[16px] font-medium">
        Every system, and how to install it
      </Link>
    </>
  );
}
