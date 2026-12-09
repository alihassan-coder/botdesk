import { useState } from "react";
import { X } from "lucide-react";
import { RISK } from "@/features/approvals/risk";
import { cn } from "@/lib/utils";
import { BY_ID, CHIEF_DETAILS } from "./demo-data";
import { Avatar, Btn } from "./parts";
import type { DemoState, Dispatch, PanelTab } from "./use-demo";

const TABS: PanelTab[] = ["Details", "Tools", "Memory"];

/**
 * The bot's details panel, as the chat's right side shows it: Details (model, security level,
 * computer, budget), Tools with the risk of each, and Memory, where a memory can be removed.
 * The tabs work; on a narrow window the panel lies over the chat.
 */
export function BotPanel({ state, act }: { state: DemoState; act: Dispatch }) {
  const bot = BY_ID[state.botId];
  const [memories, setMemories] = useState(CHIEF_DETAILS.memories);
  const mine = bot.id === "chief";
  return (
    <div className="tour-panel absolute inset-y-0 right-0 z-10 flex w-[300px] flex-col border-l bg-background text-[13px] shadow-xl lg:static lg:shadow-none">
      <div className="flex items-center gap-1 border-b p-2">
        <div className="flex flex-1 gap-0.5 rounded-lg bg-muted p-0.5">
          {TABS.map((tab) => (
            <button
              key={tab}
              type="button"
              tabIndex={-1}
              onClick={() => act({ type: "panelTab", tab })}
              className={cn(
                "flex-1 cursor-pointer rounded-md px-2 py-1 text-[12px] transition-colors",
                state.panelTab === tab ? "bg-background font-medium shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {tab}
            </button>
          ))}
        </div>
        <Btn look="ghost" className="w-7 px-0" onClick={() => act({ type: "panel", open: false })}>
          <X />
        </Btn>
      </div>
      <div key={state.panelTab} className="tour-scroll min-h-0 flex-1 overflow-y-auto p-4">
        {state.panelTab === "Details" && (
          <div className="tour-rise">
            <Avatar botId={bot.id} size="lg" plain />
            <div className="mt-2 text-[16px] font-bold">{bot.name}</div>
            <div className="text-muted-foreground">
              {bot.role} · @{bot.handle}
            </div>
            <p className="mt-2.5 leading-relaxed">{mine ? CHIEF_DETAILS.about : bot.line}</p>
            <dl className="mt-4 space-y-2.5">
              {CHIEF_DETAILS.facts.map(([label, value]) => (
                <div key={label} className="flex gap-3">
                  <dt className="w-28 shrink-0 text-muted-foreground">{label}</dt>
                  <dd className="font-medium">{value}</dd>
                </div>
              ))}
            </dl>
            <div className="mt-4 flex justify-between">
              <span className="text-muted-foreground">Budget this month</span>
              <span className="font-medium tabular-nums">{mine ? "$31.40 of $80.00" : "$4.10 of $20.00"}</span>
            </div>
            <div className="mt-2 h-1 overflow-hidden rounded-full bg-muted">
              <div className={cn("tour-fill h-full rounded-full bg-foreground", mine ? "w-[39%]" : "w-[21%]")} />
            </div>
            <div className="mt-4 text-muted-foreground">Always allowed</div>
            <p className="mt-1 text-[12px] text-muted-foreground">
              Nothing yet. When you approve one of this bot&apos;s actions, tick Always allow and it shows here.
            </p>
          </div>
        )}
        {state.panelTab === "Tools" && (
          <ul className="space-y-2">
            {CHIEF_DETAILS.tools.map(({ name, app, risk }, i) => {
              const { label, icon: Icon } = RISK[risk];
              return (
                <li key={name} className="tour-rise rounded-xl border p-3" style={{ "--i": i } as React.CSSProperties}>
                  <div className="font-medium">{name}</div>
                  <div className="text-[12px] text-muted-foreground">{app}</div>
                  <span className="mt-2 inline-flex items-center gap-1 rounded-md bg-muted px-1.5 py-0.5 text-[11.5px]">
                    <Icon className="size-3" /> {label}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
        {state.panelTab === "Memory" && (
          <ul className="space-y-2">
            {(mine ? memories : []).map((memory) => (
              <li key={memory} className="tour-rise flex items-start gap-2 rounded-xl border p-3">
                <span className="flex-1 leading-snug">{memory}</span>
                <Btn look="ghost" className="-m-1 size-6 px-0" onClick={() => setMemories((all) => all.filter((each) => each !== memory))}>
                  <X />
                </Btn>
              </li>
            ))}
            {(!mine || memories.length === 0) && <li className="text-muted-foreground">Nothing remembered yet.</li>}
          </ul>
        )}
      </div>
    </div>
  );
}
