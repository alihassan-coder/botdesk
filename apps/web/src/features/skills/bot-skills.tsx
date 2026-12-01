import { useEffect } from "react";
import Link from "next/link";
import { BookOpen } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { actions, useSkills } from "@/data/store";
import type { Bot } from "@/data/types";
import { SkillSource } from "./skill-source";

/**
 * A bot's Skills tab: which of the library's skills it has. Anyone who may edit the bot switches them,
 * as with its Tools. The bot sees each skill's name and when to use it, and reads it when a task matches.
 */
export function BotSkills({ bot }: { bot: Bot }) {
  const library = useSkills();

  useEffect(() => {
    void actions.loadSkills();
  }, []);

  if (library.status === "loading" && library.items.length === 0) return <Skeleton className="h-24 rounded-xl" />;
  if (library.status === "error" && library.items.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2 py-6 text-sm text-muted-foreground">
        <p>Couldn&apos;t load the skills.</p>
        <Button variant="outline" size="sm" onClick={() => void actions.loadSkills()}>
          Try again
        </Button>
      </div>
    );
  }
  if (library.items.length === 0) {
    return (
      <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed p-6 text-center text-sm text-muted-foreground">
        <BookOpen className="size-5" aria-hidden />
        <p className="text-pretty">Your library has no skills yet. Skills are your team&apos;s know-how, written once for any bot.</p>
        <Button asChild variant="outline" size="sm">
          <Link href="/skills">Open Skills</Link>
        </Button>
      </div>
    );
  }

  const on = library.items.filter((s) => s.botIds.includes(bot.id)).length;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-pretty text-muted-foreground">
        {on === 0 ? `${bot.name} has no skills yet.` : `${bot.name} has ${on} of ${library.items.length}.`} It reads a skill when a task
        matches what it&apos;s for.
      </p>
      <ul className="divide-y rounded-xl border">
        {library.items.map((skill) => {
          const checked = skill.botIds.includes(bot.id);
          return (
            <li key={skill.id} className="flex items-start gap-3 px-3 py-3">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-xs font-semibold">{skill.name}</span>
                  <SkillSource skill={skill} />
                </div>
                <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">{skill.description}</p>
              </div>
              <Switch
                checked={checked}
                aria-label={`${checked ? "Switch off" : "Switch on"} ${skill.name} for ${bot.name}`}
                onCheckedChange={async (next) => {
                  const result = await actions.setBotSkill(bot.id, skill.id, next);
                  if (!result.ok) toast.error(result.error);
                }}
              />
            </li>
          );
        })}
      </ul>
      <Link href="/skills" className="self-start text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
        Manage the library
      </Link>
    </div>
  );
}
