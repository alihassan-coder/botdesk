import { ChevronRight } from "lucide-react";
import { useBots } from "@/data/store";
import type { Skill } from "@/data/types";
import { BotAvatar } from "@/features/bots/bot-avatar";
import { pluralize } from "@/lib/format";
import { SkillSource } from "./skill-source";

/** The most bot avatars a card shows before "+N". */
const AVATARS = 4;

/** One skill in the library: its name, when to use it, where it came from and which bots have it. Opens the skill. */
export function SkillCard({ skill, onOpen }: { skill: Skill; onOpen: () => void }) {
  const bots = useBots().filter((b) => skill.botIds.includes(b.id));
  const more = bots.length - AVATARS;

  return (
    <button
      type="button"
      onClick={onOpen}
      className="group flex w-full items-start gap-4 rounded-2xl border bg-card p-5 text-left transition-colors hover:bg-accent/40 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <h3 className="font-mono text-sm font-semibold tracking-tight">{skill.name}</h3>
          <SkillSource skill={skill} />
        </div>
        <p className="mt-1.5 line-clamp-2 text-sm text-pretty text-muted-foreground">{skill.description}</p>
        <div className="mt-3 flex items-center gap-2 text-xs text-muted-foreground">
          {bots.length > 0 ? (
            <>
              <span className="flex -space-x-1.5">
                {bots.slice(0, AVATARS).map((bot) => (
                  <BotAvatar key={bot.id} name={bot.name} color={bot.avatarColor} size="sm" className="bot-cutout [--cutout:var(--card)]" />
                ))}
              </span>
              <span>
                {bots.length === 1 ? `On for ${bots[0].name}` : `On for ${pluralize(bots.length, "bot")}`}
                {more > 0 && <span className="sr-only"> ({more} not shown)</span>}
              </span>
            </>
          ) : (
            <span>Not on for any bot yet</span>
          )}
          <span aria-hidden>·</span>
          <span>{pluralize(skill.files.length, "file")}</span>
        </div>
      </div>
      <ChevronRight className="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden />
    </button>
  );
}
