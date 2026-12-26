"use client";

import { useMemo, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowUp, CalendarClock, Inbox, Loader } from "lucide-react";
import { TimeAgo } from "@/components/time-ago";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { actions, useApprovals, useBots, useCurrentUser, useRoutines, useThreads } from "@/data/store";
import type { Bot, Thread } from "@/data/types";
import { AwayReport } from "@/features/home/away-report";
import { useAwayReport } from "@/features/home/use-away-report";
import { BotAvatar } from "@/features/bots/bot-avatar";
import { formatInZone } from "@/lib/format";
import { botsWithChats, firstName, greeting, statusWord, upcomingRoutines } from "@/lib/home";
import { cn } from "@/lib/utils";

const neverChanges = () => () => {};

/**
 * "/home" on bigger screens: your team at a glance, instead of dropping you into the last chat. First what
 * your bots did while you were away (what it already lists isn't listed again further down). Ask a
 * bot (or a group) something right here; see what waits for you, which bots are working, and
 * what runs next. Every item opens the chat or page it's about.
 */
export function HomeDashboard() {
  const me = useCurrentUser();
  const bots = useBots();
  const threads = useThreads();
  const approvals = useApprovals();
  const routines = useRoutines();
  const waiting = approvals.filter((a) => a.status === "pending");
  // A bot whose approval waits is waiting on you, even before its chat (and its run) was opened here.
  const team = useMemo(() => {
    const asking = new Set(approvals.filter((a) => a.status === "pending").map((a) => a.botId));
    const shown = bots.map((b) => (asking.has(b.id) && b.status !== "working" ? { ...b, status: "waiting-approval" as const, statusText: undefined } : b));
    return botsWithChats(shown, threads);
  }, [approvals, bots, threads]);
  const away = useAwayReport();
  const inReport = new Set(away.report && away.size === "full" ? [...away.report.approvalIds, ...away.report.nextUp.map((n) => n.routineId)] : []);
  const alsoWaiting = waiting.filter((a) => !inReport.has(a.id));
  const working = bots.filter((b) => b.status === "working").length;
  const next = upcomingRoutines(routines);
  const comingUp = next.filter((r) => !inReport.has(r.id));
  // The greeting needs the visitor's own clock: read it once hydrated.
  const hour = useSyncExternalStore(neverChanges, () => new Date().getHours(), () => -1);

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-8 px-6 py-10 lg:py-14">
        <header className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight text-balance">
            {hour < 0 ? "Hello" : greeting(hour)}
            {me?.name ? `, ${firstName(me.name)}` : ""}
          </h1>
          {(!away.report || away.report.firstVisit) && (
            <p className="text-sm text-muted-foreground">Your team is here. Ask for something, or pick up where a bot needs you.</p>
          )}
          <AwayReport className="has-[section]:mt-4" />
        </header>

        <AskYourTeam bots={bots} threads={threads} />

        <nav aria-label="At a glance" className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
          <Link href="/approvals" className="inline-flex items-center gap-1.5 hover:underline underline-offset-4">
            <Inbox className="size-4 text-muted-foreground" aria-hidden />
            <span className={cn(waiting.length > 0 && "font-medium")}>{waiting.length === 0 ? "Nothing waiting for you" : `${waiting.length} waiting for you`}</span>
          </Link>
          <span className="inline-flex items-center gap-1.5">
            <Loader className={cn("size-4 text-muted-foreground", working > 0 && "text-brand motion-safe:animate-spin")} aria-hidden />
            {working === 0 ? "No bot working right now" : working === 1 ? "1 bot working" : `${working} bots working`}
          </span>
          {next[0]?.nextRunAt && next[0].timezone && (
            <Link href="/routines" className="inline-flex items-center gap-1.5 hover:underline underline-offset-4">
              <CalendarClock className="size-4 text-muted-foreground" aria-hidden />
              Next: {next[0].name}, {formatInZone(next[0].nextRunAt, next[0].timezone)}
            </Link>
          )}
        </nav>

        {alsoWaiting.length > 0 && (
          <section aria-labelledby="home-waiting" className="flex flex-col gap-2">
            <SectionTitle id="home-waiting" action={<Link href="/approvals" className="text-sm text-muted-foreground hover:text-foreground">See all</Link>}>
              Waiting for you
            </SectionTitle>
            <ul className="flex flex-col divide-y rounded-xl border">
              {alsoWaiting.slice(0, 3).map((approval) => {
                const bot = bots.find((b) => b.id === approval.botId);
                return (
                  <li key={approval.id}>
                    <Link href={`/chat/${approval.threadId}`} className="flex items-start gap-3 p-3 hover:bg-muted/50 focus-visible:bg-muted/50">
                      {bot && <BotAvatar name={bot.name} color={bot.avatarColor} size="sm" />}
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-medium">{approval.title}</span>
                        <span className="block truncate text-xs text-muted-foreground">
                          {bot ? `${bot.name}: ` : ""}{approval.summary}
                        </span>
                      </span>
                      <TimeAgo iso={approval.requestedAt} className="shrink-0 text-xs text-muted-foreground" />
                    </Link>
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        <section aria-labelledby="home-bots" className="flex flex-col gap-2">
          <SectionTitle id="home-bots" action={<Link href="/bots/new" className="text-sm text-muted-foreground hover:text-foreground">New bot</Link>}>
            Your bots
          </SectionTitle>
          <ul className="grid gap-3 sm:grid-cols-2">
            {team.map(({ bot, chat }) => (
              <li key={bot.id}>
                <BotCard bot={bot} chat={chat} />
              </li>
            ))}
          </ul>
        </section>

        {comingUp.length > 0 && (
          <section aria-labelledby="home-next" className="flex flex-col gap-2">
            <SectionTitle id="home-next" action={<Link href="/routines" className="text-sm text-muted-foreground hover:text-foreground">Routines</Link>}>
              Coming up
            </SectionTitle>
            <ul className="flex flex-col divide-y rounded-xl border">
              {comingUp.map((routine) => {
                const bot = bots.find((b) => b.id === routine.botId);
                return (
                  <li key={routine.id} className="flex items-center gap-3 p-3 text-sm">
                    <CalendarClock className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                    <span className="min-w-0 flex-1 truncate">
                      <span className="font-medium">{routine.name}</span>
                      {bot && <span className="text-muted-foreground"> by {bot.name}</span>}
                    </span>
                    {routine.nextRunAt && routine.timezone && (
                      <span className="shrink-0 text-xs text-muted-foreground">{formatInZone(routine.nextRunAt, routine.timezone)}</span>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}

function SectionTitle({ id, action, children }: { id: string; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <h2 id={id} className="text-sm font-medium text-muted-foreground">{children}</h2>
      {action}
    </div>
  );
}

/** One bot: who it is, what it's doing, the last word in your chat with it. Opens that chat. */
function BotCard({ bot, chat }: { bot: Bot; chat?: Thread }) {
  const body = (
    <>
      <BotAvatar name={bot.name} color={bot.avatarColor} status={bot.status} />
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-2">
          <span className="truncate text-sm font-medium">{bot.name}</span>
          {chat && chat.unread > 0 && (
            <span className="grid h-5 min-w-5 place-items-center rounded-full bg-brand px-1.5 text-[11px] font-semibold text-brand-foreground" aria-label={`${chat.unread} unread`}>
              {chat.unread}
            </span>
          )}
        </span>
        <span className={cn("block text-xs", bot.status === "working" || bot.status === "waiting-approval" ? "font-medium text-brand" : "text-muted-foreground")}>
          {bot.statusText && bot.status !== "idle" ? bot.statusText : statusWord(bot.status)}
          {bot.role ? <span className="font-normal text-muted-foreground"> · {bot.role}</span> : null}
        </span>
        {chat?.lastMessagePreview && <span className="mt-1 line-clamp-2 text-xs text-muted-foreground">{chat.lastMessagePreview}</span>}
      </span>
    </>
  );
  const card = "flex h-full items-start gap-3 rounded-xl border p-3 motion-safe:transition-colors hover:bg-muted/50 focus-visible:bg-muted/50";
  return chat ? (
    <Link href={`/chat/${chat.id}`} className={card}>{body}</Link>
  ) : (
    <div className={card}>{body}</div>
  );
}

/**
 * Ask a bot (or a group) right from home: pick who, write, Enter. The message goes to that chat and
 * the chat opens, where the reply streams in. Starts on the chat you used last.
 */
function AskYourTeam({ bots, threads }: { bots: Bot[]; threads: Thread[] }) {
  const router = useRouter();
  const targets = useMemo(
    () =>
      threads
        .filter((t) => !t.beganIn && (t.kind === "dm" ? bots.some((b) => b.id === t.botId) : true))
        .map((t) => ({ id: t.id, label: t.title, group: t.kind === "group" })),
    [bots, threads],
  );
  const [targetId, setTargetId] = useState<string | undefined>(undefined);
  const [text, setText] = useState("");
  const chosen = targets.find((t) => t.id === targetId) ?? targets[0];

  function send() {
    if (!chosen || !text.trim()) return;
    actions.sendMessage(chosen.id, text.trim());
    setText("");
    router.push(`/chat/${chosen.id}`);
  }

  if (!chosen) return null;
  return (
    <form
      aria-label="Ask your team"
      className="rounded-[22px] border bg-background shadow-xs focus-within:shadow-sm focus-within:ring-2 focus-within:ring-ring/40"
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
    >
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            send();
          }
        }}
        rows={2}
        placeholder={`What should ${chosen.label} do?`}
        aria-label={`Message ${chosen.label}`}
        className="field-sizing-content block max-h-48 min-h-16 w-full resize-none bg-transparent px-4 pt-3.5 pb-1 text-[15px] leading-6 outline-none placeholder:text-muted-foreground"
      />
      <div className="flex items-center gap-2 px-2 pb-2">
        <Select value={chosen.id} onValueChange={setTargetId}>
          <SelectTrigger size="sm" className="h-8 w-auto max-w-56 rounded-full border-transparent bg-muted/60 shadow-none" aria-label="Who to ask">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {targets.map((t) => (
              <SelectItem key={t.id} value={t.id}>
                {t.label}
                {t.group && <span className="text-muted-foreground"> (group)</span>}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Button type="submit" size="icon" className="ml-auto shrink-0 rounded-full" disabled={!text.trim()} aria-label="Send">
          <ArrowUp />
        </Button>
      </div>
    </form>
  );
}
