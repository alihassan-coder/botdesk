"use client";

import type { ReactNode } from "react";
import { Desk } from "./desk";
import { useYourBot } from "./your-bot";

/** The page's receipt, with the bot the visitor named standing behind it, ready for its first job. */
export function YourBotDesk({ children }: { children: ReactNode }) {
  const { bot } = useYourBot();
  return (
    <Desk
      bots={[{ id: "yours", bot, mood: "ready" }]}
      botsClassName="justify-center [--desk-bot:11rem] sm:[--desk-bot:15rem] lg:[--desk-bot:18rem]"
      panelClassName="receipt-paper px-5 pt-10 pb-10 sm:px-10 sm:pt-12 sm:pb-14"
    >
      {children}
    </Desk>
  );
}
