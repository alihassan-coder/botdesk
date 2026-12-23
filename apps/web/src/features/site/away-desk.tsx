import type { ReactNode } from "react";
import { BotCharacter } from "@botdesk/characters";
import { Check, Send, TriangleAlert } from "lucide-react";
import { Desk } from "./desk";
import { TEAM, type SiteBot } from "./team";

const SIZE = "[--desk-bot:6.25rem] sm:[--desk-bot:9rem]";

/**
 * The report on Home the next morning (features/home/away-card.tsx), with a night's sample work. Each
 * bot behind the desk looks the way its line in the report reads.
 */
export function AwayDesk() {
  return (
    <Desk
      bots={[
        { bot: TEAM.researcher, mood: "done", className: SIZE },
        { bot: TEAM.bugs, mood: "attention", className: SIZE },
        { bot: TEAM.inbox, mood: "approval", className: SIZE },
      ]}
      botsClassName="justify-between sm:justify-start"
      panelClassName="desk-night"
    >
      <div className="px-4 pt-8 pb-4 sm:px-7 sm:pt-10">
        <h3 className="text-lg leading-snug font-semibold tracking-tight">While you were away: 2 done, 1 didn&apos;t work, 1 needs you</h3>
        <p className="mt-0.5 text-sm text-muted-foreground">The last 9 hours, from what your bots&apos; tools recorded.</p>
      </div>
      <div className="flex flex-col gap-5 border-t px-4 pt-5 pb-6 sm:px-7">
        <Group title="Needs you">
          <Row bot={TEAM.inbox} title="Reply to Vicky (Globex)" when="6:12 AM">
            <Send className="text-brand" aria-hidden /> Wants to send an email. It waits for your yes.
          </Row>
        </Group>
        <Group title="Didn't work">
          <Row bot={TEAM.bugs} title="Restart the test server" when="2:40 AM">
            <TriangleAlert className="text-destructive" aria-hidden /> The server didn&apos;t answer, so nothing was changed.
          </Row>
        </Group>
        <Group title="Done">
          <Row bot={TEAM.researcher} title="Rival prices, every Monday" when="1:05 AM">
            <Check className="text-success" aria-hidden /> Read 6 pages and saved prices.xlsx.
          </Row>
          <Row bot={TEAM.inbox} title="Sort the new email" when="6:10 AM">
            <Check className="text-success" aria-hidden /> Put a label on 14 emails.
          </Row>
        </Group>
      </div>
    </Desk>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2.5">
      <h4 className="text-sm font-medium text-muted-foreground">{title}</h4>
      <ul className="flex flex-col gap-3.5">{children}</ul>
    </section>
  );
}

function Row({ bot, title, when, children }: { bot: SiteBot; title: string; when: string; children: ReactNode }) {
  return (
    <li className="flex gap-3 text-sm">
      <span className="mt-0.5 inline-flex size-6 shrink-0">
        <BotCharacter shape={bot.shape} color={bot.color} light={false} life={0.35} className="size-full scale-[1.14] overflow-visible" />
      </span>
      <div className="min-w-0 flex-1">
        <p className="flex items-baseline justify-between gap-3">
          <span className="font-medium">{title}</span>
          <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{when}</span>
        </p>
        <p className="mt-0.5 flex gap-2 text-pretty text-muted-foreground [&_svg]:mt-[0.2em] [&_svg]:size-4 [&_svg]:shrink-0">{children}</p>
      </div>
    </li>
  );
}
