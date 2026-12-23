"use client";

import { useSyncExternalStore, type ReactNode } from "react";
import Image from "next/image";
import { BookOpen, ChevronLeft, ChevronRight, Copy, Share, SquarePlus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { canInstall, install, subscribeInstallPrompt } from "@/lib/install-prompt";

/*
 * Getting BotDesk onto a phone, which is a page put on the home screen: no app store. An iPhone shows
 * notifications only from there, so its two steps are drawn; Android can be asked with a button.
 */

/** iPhone and iPad, in a browser tab. */
export function HomeScreenSteps() {
  return (
    <div className="flex max-w-xl flex-col gap-5">
      <p className="text-sm">An iPhone shows notifications from BotDesk once it&apos;s on your home screen. That takes two steps.</p>
      <ol className="grid gap-5 @md:grid-cols-2">
        <Step number={1} title="Tap Share" hint="At the bottom or top of the browser. Can't see it? Tap ••• first." drawing={<ShareBar />} />
        <Step number={2} title="Choose Add to Home Screen" hint="Scroll down in the list if it isn't there yet, then tap Add." drawing={<ShareSheet />} />
      </ol>
      <div className="flex items-center gap-3 text-sm">
        <Image src="/icons/app-icon-192.png" alt="" width={44} height={44} className="shrink-0" unoptimized />
        <p>Then open BotDesk from your home screen, sign in, and come back to this page to switch notifications on. It needs iOS 16.4 or newer.</p>
      </div>
    </div>
  );
}

function Step({ number, title, hint, drawing }: { number: number; title: string; hint: string; drawing: ReactNode }) {
  return (
    <li className="flex min-w-0 flex-col gap-3">
      <div aria-hidden className="relative h-36 overflow-hidden rounded-2xl bg-muted">{drawing}</div>
      <div className="text-sm">
        <p className="font-medium">{number}. {title}</p>
        <p className="text-muted-foreground">{hint}</p>
      </div>
    </li>
  );
}

/** The lower end of a phone: a page, and the browser's bar with Share lit up. */
function ShareBar() {
  return (
    <div className="absolute inset-x-6 -top-6 bottom-5 flex flex-col justify-end rounded-b-[1.75rem] border-x-4 border-b-4 border-foreground/80 bg-background">
      <div className="flex flex-col gap-2 px-5 pb-4">
        <Line className="w-3/4" />
        <Line className="w-1/2" />
      </div>
      <div className="flex items-center justify-between border-t px-4 py-2 text-muted-foreground/60">
        <ChevronLeft className="size-4" />
        <ChevronRight className="size-4" />
        <span className="grid size-9 place-items-center rounded-full bg-brand text-brand-foreground"><Share className="size-4.5" /></span>
        <BookOpen className="size-4" />
        <Copy className="size-4" />
      </div>
    </div>
  );
}

/** The list Share opens, sliding up over the page, with the row to pick lit up. */
function ShareSheet() {
  return (
    <div className="absolute inset-x-6 -bottom-4 top-6 flex flex-col gap-1.5 rounded-t-3xl border-x-4 border-t-4 border-foreground/80 bg-background p-3">
      <div className="flex h-8 items-center px-2.5"><Line className="w-2/5" /></div>
      <div className="flex h-10 items-center justify-between gap-2 rounded-xl bg-brand px-2.5 text-[13px] font-medium text-brand-foreground">
        <span className="truncate">Add to Home Screen</span> <SquarePlus className="size-4.5 shrink-0" />
      </div>
      <div className="flex h-8 items-center px-2.5"><Line className="w-1/3" /></div>
    </div>
  );
}

function Line({ className }: { className: string }) {
  return <span className={`h-2 rounded-full bg-muted-foreground/20 ${className}`} />;
}

/** Android, in a browser tab: notifications work here too, so this is only for having it as an app. */
export function InstallOnThisPhone() {
  const offered = useSyncExternalStore(subscribeInstallPrompt, canInstall, () => false);
  return (
    <div className="flex max-w-md flex-col items-start gap-3 text-sm">
      <div>
        <h3 className="text-base font-medium">Put BotDesk on your home screen</h3>
        <p className="mt-0.5 text-muted-foreground">
          {offered ? "It then opens like any other app. Nothing to download from a store." : "In your browser's menu, tap Add to Home screen. It then opens like any other app."}
        </p>
      </div>
      {offered && <Button variant="outline" className="max-sm:h-11" onClick={() => void install()}>Add to home screen</Button>}
    </div>
  );
}

/** A computer: where to go on the phone. */
export function AddressForYourPhone() {
  const { host, origin } = window.location;
  async function copy() {
    try {
      await navigator.clipboard.writeText(origin);
      toast.success("Address copied");
    } catch {
      toast.error("Couldn't copy it. Type it over instead.");
    }
  }
  return (
    <div className="max-w-md text-sm">
      <h3 className="text-base font-medium">Get BotDesk on your phone</h3>
      <p className="mt-0.5 text-muted-foreground">Open this address on your phone and sign in. Then go to Settings, Notifications: it shows the rest.</p>
      <div className="mt-3 flex items-center gap-2">
        <span className="min-w-0 truncate rounded-lg bg-muted px-3 py-1.5 font-medium select-all">{host}</span>
        <Button variant="outline" onClick={() => void copy()}>Copy</Button>
      </div>
    </div>
  );
}
