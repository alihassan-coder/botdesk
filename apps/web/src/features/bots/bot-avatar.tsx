import { BotCharacter, shapeForName, type Mood } from "@botdesk/characters";
import { cn } from "@/lib/utils";
import { initialOf } from "@/lib/format";
import type { BotAvatarColor, BotStatus } from "@/data/types";
import { BOT_STATUS } from "./bot-status";

/*
 * A bot's avatar is its character (packages/characters): a flat shape picked from its name,
 * in its colour, with eyes that show what it is doing and the online light for its status.
 * Lists keep them calm (blinks and their status only); the large size also watches the
 * pointer and reacts when hovered.
 */

/** Each stored colour, as the character colour it shows. Exported so pickers can show them. */
export const BOT_COLOR_HEX: Record<BotAvatarColor, string> = {
  indigo: "#3B30FF",
  violet: "#8F88FF",
  sky: "#2E9BFF",
  emerald: "#1FCB8B",
  amber: "#FFC233",
  rose: "#FF5FA8",
  orange: "#FF7A2F",
  slate: "#7C7A99",
};

/** The face each status shows. */
export const STATUS_MOOD: Record<BotStatus, Mood> = {
  idle: "ready",
  working: "working",
  "waiting-approval": "approval",
  sleeping: "sleeping",
  error: "attention",
};

const SIZE_CLASS = {
  sm: "size-6",
  md: "size-9 group-data-[collapsible=icon]:size-8",
  lg: "size-14",
};

interface BotAvatarProps {
  name: string;
  color: BotAvatarColor;
  size?: keyof typeof SIZE_CLASS;
  /** Shows the bot's status: its light and its face. Without it the bot looks ready and has no light. */
  status?: BotStatus;
  className?: string;
}

export function BotAvatar({ name, color, size = "md", status, className }: BotAvatarProps) {
  const lively = size === "lg";
  return (
    <span
      title={status ? BOT_STATUS[status].label : undefined}
      className={cn("relative inline-flex shrink-0", SIZE_CLASS[size], className)}
    >
      <BotCharacter
        shape={shapeForName(name)}
        color={BOT_COLOR_HEX[color]}
        mood={status ? STATUS_MOOD[status] : "ready"}
        light={status !== undefined}
        track={lively}
        reacts={lively}
        life={lively ? 0.8 : 0.35}
        className="size-full scale-[1.14] overflow-visible"
      />
    </span>
  );
}

/** A human member: their initial on a neutral circle, so bots stand out. */
export function MemberAvatar({ name, size = "md", className }: { name: string; size?: keyof typeof SIZE_CLASS; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        "grid shrink-0 place-items-center rounded-full bg-muted font-semibold text-foreground select-none",
        size === "sm" ? "text-[11px]" : size === "lg" ? "text-xl" : "text-sm group-data-[collapsible=icon]:text-[13px]",
        SIZE_CLASS[size],
        className,
      )}
    >
      {initialOf(name)}
    </span>
  );
}
