"use client";

import { Monitor } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import type { Bot } from "@/data/types";
import { ComputerScreen } from "./computer-screen";

/**
 * Watch, from the chat: the bot's cloud computer, live, in a side panel while it works, with Take over
 * as on its own page. Offered only while it works, so watching never keeps an idle computer awake.
 */
export function WatchComputer({ bot }: { bot: Bot }) {
  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button variant="outline" size="sm">
          <Monitor data-icon="inline-start" /> Watch
        </Button>
      </SheetTrigger>
      <SheetContent side="right" className="w-full gap-0 sm:max-w-2xl">
        <SheetHeader>
          <SheetTitle>{bot.name}&apos;s computer</SheetTitle>
          <SheetDescription>Live while {bot.name} works, about a picture a second. Take over to click and type.</SheetDescription>
        </SheetHeader>
        <div className="overflow-y-auto px-4 pb-4">
          <ComputerScreen bot={bot} />
        </div>
      </SheetContent>
    </Sheet>
  );
}
