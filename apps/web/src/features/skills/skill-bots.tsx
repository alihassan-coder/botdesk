import { toast } from "sonner";
import { Switch } from "@/components/ui/switch";
import { actions, useBots } from "@/data/store";
import { BotAvatar } from "@/features/bots/bot-avatar";

/** Which bots have this skill: anyone may switch it on or off for any bot, as with a bot's Tools. */
export function SkillBots({ skillId, botIds }: { skillId: string; botIds: string[] }) {
  const bots = useBots();
  return (
    <section className="flex flex-col gap-2" aria-labelledby="skill-bots">
      <h3 id="skill-bots" className="text-sm font-semibold">
        Bots with this skill
      </h3>
      {bots.length === 0 ? (
        <p className="text-sm text-muted-foreground">No bots yet.</p>
      ) : (
        <ul className="divide-y rounded-xl border">
          {bots.map((bot) => {
            const on = botIds.includes(bot.id);
            const label = `${on ? "Switch off" : "Switch on"} for ${bot.name}`;
            return (
              <li key={bot.id} className="flex items-center gap-3 px-3 py-2.5">
                <BotAvatar name={bot.name} color={bot.avatarColor} size="sm" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">{bot.name}</p>
                  {bot.role && <p className="truncate text-xs text-muted-foreground">{bot.role}</p>}
                </div>
                <Switch
                  checked={on}
                  aria-label={label}
                  onCheckedChange={async (next) => {
                    const result = await actions.setBotSkill(bot.id, skillId, next);
                    if (!result.ok) toast.error(result.error);
                  }}
                />
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
