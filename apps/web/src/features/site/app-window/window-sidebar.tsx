import type { ReactNode } from "react";
import { BookOpen, ChevronDown, ChevronsUpDown, FolderOpen, Inbox, PanelLeft, Plug, Repeat, Search, Settings, SquarePen, Store } from "lucide-react";
import { BotdeskLockup } from "@/features/shell/logo";
import { cn } from "@/lib/utils";
import { BOTS, CHIEF, liveBot, type DemoBot } from "./demo-data";
import { Avatar } from "./parts";
import type { DemoState, Dispatch } from "./use-demo";

/**
 * The app's sidebar, row for row: approvals at the top, Chief pinned, the team, the workspace.
 * Every row that leads somewhere in the demo works: a bot opens its chat, Approvals, Routines and
 * Connect apps open theirs. It scrolls, as the app's does, when the window is short.
 */
export function WindowSidebar({ state, act, waiting }: { state: DemoState; act: Dispatch; waiting: number }) {
  const inChat = (id: string) => state.screen === "chat" && state.botId === id;
  return (
    <div className="tour-scroll hidden w-[244px] shrink-0 flex-col overflow-y-auto border-r bg-sidebar px-2 pt-3 pb-4 md:flex lg:w-[256px]">
      <div className="flex items-center justify-between px-2">
        <BotdeskLockup className="h-[19px] w-auto" />
        <PanelLeft className="size-4 text-muted-foreground" />
      </div>
      <div className="mt-3 flex h-9 items-center gap-2 rounded-lg border bg-background px-2 text-[13.5px]">
        <span className="grid size-5 place-items-center rounded-md bg-brand text-[11px] font-semibold text-white">A</span>
        <span className="flex-1">Acme Labs</span>
        <ChevronsUpDown className="size-3.5 text-muted-foreground" />
      </div>
      <div className="mt-2 flex gap-1.5">
        <div className="flex h-9 flex-1 items-center gap-2 rounded-lg border bg-background px-2 text-[13.5px] text-muted-foreground">
          <Search className="size-3.5" />
          <span className="flex-1">Search</span>
          <span className="text-[11px]">Ctrl+K</span>
        </div>
        <span className="grid w-9 place-items-center rounded-lg border bg-background">
          <SquarePen className="size-3.5" />
        </span>
      </div>

      <Row active={state.screen === "approvals"} onClick={() => act({ type: "open", screen: "approvals" })} className="mt-3">
        <Inbox className="size-4" />
        <span className="flex-1">Approvals</span>
        {waiting > 0 && <span className="text-[12px] font-medium text-brand">{waiting}</span>}
      </Row>

      <Label>Pinned</Label>
      <BotRow bot={CHIEF} active={inChat("chief")} seen={state.seen.includes("chief")} onClick={() => act({ type: "open", screen: "chat", botId: "chief" })} />
      <Label>Bots</Label>
      {BOTS.map((bot) => (
        <BotRow key={bot.id} bot={liveBot(bot.id, state.decided)} active={inChat(bot.id)} seen={state.seen.includes(bot.id)} onClick={() => act({ type: "open", screen: "chat", botId: bot.id, panel: false })} />
      ))}

      <Label>Workspace</Label>
      <Row active={state.screen === "routines"} onClick={() => act({ type: "open", screen: "routines" })}>
        <Repeat className="size-4" /> Routines
      </Row>
      <Row>
        <BookOpen className="size-4" /> Skills
      </Row>
      <Row>
        <FolderOpen className="size-4" /> Files
      </Row>
      <Row active={state.screen === "apps"} onClick={() => act({ type: "open", screen: "apps" })}>
        <Plug className="size-4" /> Connect apps
      </Row>
      <Row>
        <Store className="size-4" /> Marketplace
      </Row>
      <Row>
        <Settings className="size-4" /> Settings
      </Row>
    </div>
  );
}

function Label({ children }: { children: ReactNode }) {
  return (
    <div className="mt-3 mb-0.5 flex items-center gap-1 px-2 text-[12px] text-muted-foreground">
      <ChevronDown className="size-3" />
      {children}
    </div>
  );
}

function Row({ active, onClick, className, children }: { active?: boolean; onClick?: () => void; className?: string; children: ReactNode }) {
  const look = cn(
    "flex w-full shrink-0 items-center gap-2.5 rounded-lg px-2 py-1.5 text-left text-[13.5px] transition-colors duration-150",
    active && "bg-sidebar-accent",
    onClick && "cursor-pointer hover:bg-sidebar-accent",
    className,
  );
  if (!onClick) return <div className={look}>{children}</div>;
  return (
    <button type="button" tabIndex={-1} onClick={onClick} className={look}>
      {children}
    </button>
  );
}

function BotRow({ bot, active, seen, onClick }: { bot: DemoBot; active: boolean; seen: boolean; onClick: () => void }) {
  const unread = !seen && !active ? bot.unread : undefined;
  return (
    <Row active={active} onClick={onClick} className="gap-2.5 py-2">
      <Avatar botId={bot.id} size="md" status={bot.status} />
      <span className="min-w-0 flex-1 leading-snug">
        <span className="flex items-baseline gap-2">
          <span className="flex-1 truncate font-medium">{bot.name}</span>
          <span className="text-[11.5px] text-muted-foreground">Nov 12</span>
        </span>
        <span className="flex items-center gap-2">
          <span className={cn("flex-1 truncate text-[12px] text-muted-foreground", bot.status === "waiting-approval" && unread && "text-brand")}>
            {bot.line}
          </span>
          {unread ? (
            <span className="grid size-[18px] place-items-center rounded-full bg-brand text-[10.5px] font-semibold text-white">{unread}</span>
          ) : null}
        </span>
      </span>
    </Row>
  );
}
