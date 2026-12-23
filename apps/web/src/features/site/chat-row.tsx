import type { ReactNode } from "react";
import { BotCharacter } from "@botdesk/characters";
import { Bubble, BubbleContent } from "@/components/ui/bubble";
import { MemberAvatar } from "@/features/bots/bot-avatar";
import type { SiteBot } from "./team";

/*
 * A chat's messages as the app draws them (features/threads/message-item.tsx), without its store:
 * the names and the words here are made up.
 */

/** A bot's or a colleague's message: small face, name, then what they said and did. */
export function ChatRow({ from, children }: { from: SiteBot | string; children: ReactNode }) {
  const isPerson = typeof from === "string";
  return (
    <div className="flex gap-2.5">
      {isPerson ? (
        <MemberAvatar name={from} size="sm" className="mt-0.5" />
      ) : (
        <span className="mt-0.5 inline-flex size-6 shrink-0">
          <BotCharacter shape={from.shape} color={from.color} light={false} life={0.35} className="size-full scale-[1.14] overflow-visible" />
        </span>
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <p className="text-xs font-semibold">{isPerson ? from : from.name}</p>
        {children}
      </div>
    </div>
  );
}

/** What someone else said: a grey bubble on the left. */
export function Said({ children }: { children: ReactNode }) {
  return (
    <Bubble variant="muted" className="max-w-[56ch]">
      <BubbleContent className="rounded-2xl px-3.5 py-2.5 text-sm">{children}</BubbleContent>
    </Bubble>
  );
}

/** What you said: a black bubble on the right. */
export function YouSaid({ children }: { children: ReactNode }) {
  return (
    <Bubble align="end" className="ml-auto max-w-[44ch]">
      <BubbleContent className="rounded-2xl px-3.5 py-2.5 text-sm">
        <span className="sr-only">You: </span>
        {children}
      </BubbleContent>
    </Bubble>
  );
}

/** An @mention, in the brand's colour like in the app. */
export function At({ children }: { children: ReactNode }) {
  return <span className="font-medium text-brand">@{children}</span>;
}
