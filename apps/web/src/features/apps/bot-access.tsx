import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { actions, useAllBotTools, useBots } from "@/data/store";
import type { AccountConnection, BotToolChange, OwnApi } from "@/data/types";
import { BotAvatar } from "@/features/bots/bot-avatar";
import { botsForAccount, botsForPlugin, type BotAccess as BotAccessRow } from "@/lib/connections";
import { pluralize } from "@/lib/format";

/**
 * "Which bots may use it?", asked the moment an app is connected, so nobody has to go and find a switch.
 * Ticked already: your only bot, or the ones waiting for an app you sign in to (`botsForAccount`). The bots' Tools are loaded before this shows.
 */
export function BotAccess({ account, appName, onDone }: { account: AccountConnection; appName: string; onDone: () => void }) {
  const rows = botsForAccount(account, useBots(), useAllBotTools());
  const change = { pluginId: account.connectorId, enabled: true, connectionId: account.id };
  return <BotPicker rows={rows} change={change} appName={appName} note={account.ownerKind === "member" ? "They use your account only in your own chats with them. " : ""} onDone={onDone} />;
}

/** The same question for an app connected by its API: it has no account of its own to choose. */
export function OwnApiAccess({ api, onDone }: { api: OwnApi; onDone: () => void }) {
  const rows = botsForPlugin(api.pluginId, useBots(), useAllBotTools());
  return <BotPicker rows={rows} change={{ pluginId: api.pluginId, enabled: true, connectionId: null }} appName={api.name} onDone={onDone} />;
}

function BotPicker({ rows, change, appName, note = "", onDone }: { rows: BotAccessRow[]; change: BotToolChange; appName: string; note?: string; onDone: () => void }) {
  const [picked, setPicked] = useState(() => new Set(rows.filter((r) => r.suggested).map((r) => r.bot.id)));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);

  function pick(botId: string, on: boolean) {
    setPicked((ids) => new Set(on ? [...ids, botId] : [...ids].filter((id) => id !== botId)));
  }

  async function save() {
    setSaving(true);
    const failed: Record<string, string> = {};
    await Promise.all(
      [...picked].map(async (botId) => {
        const result = await actions.setBotTools(botId, [change]);
        if (!result.ok) failed[botId] = result.error;
      }),
    );
    setSaving(false);
    setErrors(failed);
    setPicked(new Set(Object.keys(failed))); // the ones that worked say "uses it now"
    if (Object.keys(failed).length === 0) onDone();
  }

  return (
    <section aria-labelledby="bot-access" className="flex flex-col gap-3">
      <div>
        <h2 id="bot-access" className="font-medium">Which bots may use {appName}?</h2>
        <p className="text-sm text-pretty text-muted-foreground">
          {note}Each bot keeps to its own security level, so one that asks first still asks. You can change this later in a bot&apos;s Tools.
        </p>
      </div>
      <ul className="flex max-h-[50svh] flex-col divide-y overflow-y-auto rounded-2xl border">
        {rows.map(({ bot, has, hasOther }) => {
          const id = `access-${bot.id}`;
          return (
            <li key={bot.id} className="flex items-center gap-3 px-4 py-3">
              <Checkbox id={id} checked={has || picked.has(bot.id)} disabled={has || saving} onCheckedChange={(on) => pick(bot.id, on === true)} />
              <BotAvatar name={bot.name} color={bot.avatarColor} size="sm" />
              <label htmlFor={id} className="min-w-0 flex-1 text-sm">
                <span className="block truncate font-medium">{bot.name}</span>
                <span className="block truncate text-xs text-muted-foreground">{has ? "Uses it now" : hasOther ? "Uses another account now" : bot.role}</span>
                {errors[bot.id] && <span role="alert" className="block text-xs text-pretty text-destructive">{errors[bot.id]}</span>}
              </label>
            </li>
          );
        })}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Button disabled={saving || picked.size === 0} onClick={() => void save()}>
          {saving ? "Saving…" : picked.size === 0 ? "Pick a bot" : `Let ${pluralize(picked.size, "bot")} use it`}
        </Button>
        <Button variant="ghost" disabled={saving} onClick={onDone}>Not now</Button>
      </div>
    </section>
  );
}
