import type { ComponentProps, CSSProperties, ReactNode } from "react";
import { BotAvatar } from "@/features/bots/bot-avatar";
import type { BotStatus } from "@/data/types";
import { cn } from "@/lib/utils";
import { BY_ID } from "./demo-data";

/** A demo bot's avatar, exactly as the app draws it, with its status (or `status`) unless `plain`. */
export function Avatar({ botId, size = "md", plain, status, className }: { botId: string; size?: "sm" | "md" | "lg"; plain?: boolean; status?: BotStatus; className?: string }) {
  const bot = BY_ID[botId];
  return <BotAvatar name={bot.name} color={bot.color} size={size} status={plain ? undefined : (status ?? bot.status)} className={className} />;
}

/** The bar at the top of every screen: its title, or a bot's face, name and status. */
export function TopBar({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex h-14 shrink-0 items-center gap-3 border-b px-4">
      <div className="flex min-w-0 flex-1 items-center gap-2.5">{children}</div>
      {actions}
    </div>
  );
}

/** A page's own heading under the bar, as Approvals, Routines and Connect apps have. */
export function PageTitle({ title, line }: { title: string; line: ReactNode }) {
  return (
    <div className="tour-rise">
      <div className="text-[22px] leading-tight font-bold tracking-[-0.01em]">{title}</div>
      <div className="mt-1 text-[13.5px] text-muted-foreground">{line}</div>
    </div>
  );
}

/** Part of a screen that rises in when the screen opens, after `order` others. */
export function Rise({ order, className, children }: { order: number; className?: string; children: ReactNode }) {
  return (
    <div className={cn("tour-rise", className)} style={{ "--i": order } as CSSProperties}>
      {children}
    </div>
  );
}

const BUTTON = {
  solid: "bg-primary text-primary-foreground hover:bg-primary/85",
  outline: "border bg-background hover:bg-muted",
  ghost: "hover:bg-muted",
  danger: "text-destructive hover:bg-destructive/10",
};

/**
 * A button inside the window. The window is a picture to screen readers (the tabs outside it do
 * the same things), so its buttons are for the pointer and stay out of the tab order.
 */
export function Btn({ look = "outline", className, ...props }: ComponentProps<"button"> & { look?: keyof typeof BUTTON }) {
  return (
    <button
      type="button"
      tabIndex={-1}
      className={cn(
        "inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 rounded-lg px-2.5 text-[13px] font-medium transition-[background-color,scale] duration-150 active:scale-[0.97] disabled:cursor-default disabled:opacity-60 [&_svg]:size-3.5",
        BUTTON[look],
        className,
      )}
      {...props}
    />
  );
}

/** The app's Switch, working: on is dark, off is grey. */
export function Toggle({ on, onClick }: { on: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      tabIndex={-1}
      onClick={onClick}
      className={cn("flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full p-0.5 transition-colors duration-200", on ? "bg-primary" : "bg-input")}
    >
      <span
        className={cn(
          "size-4 rounded-full bg-background shadow-sm transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]",
          on && "translate-x-4",
        )}
      />
    </button>
  );
}
