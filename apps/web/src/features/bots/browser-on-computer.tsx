import { useEffect } from "react";
import Link from "next/link";
import { Field, FieldContent, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Switch } from "@/components/ui/switch";
import { actions, useCurrentUser, useDefaultModel, useDesktops } from "@/data/store";
import type { Bot } from "@/data/types";
import { parseLocalModel } from "@/lib/local-agents";

interface BrowserOnComputerProps {
  /** As it's saved. */
  bot: Bot;
  /** The model picked in the form; "" is the organization's default. */
  modelId: string;
  value: Bot["browserOnComputer"];
  onChange: (on: boolean) => void;
}

/**
 * Whether a bot may use websites in a browser on the member's computer it works on (ADR 0058). Only for a bot that
 * works through a tool there, on a server that offers it. Owners, admins and whoever made the bot switch it on.
 * BotDesk on that computer has to be new enough (ADR 0064): when it isn't, that's said here.
 */
export function BrowserOnComputer({ bot, modelId, value, onChange }: BrowserOnComputerProps) {
  const me = useCurrentUser();
  const byDefault = useDefaultModel()?.id ?? "";
  const desktops = useDesktops();
  const agent = parseLocalModel(modelId || byDefault)?.agent;
  const isOffered = typeof bot.browserOnComputer === "boolean" && agent !== undefined;
  useEffect(() => {
    if (isOffered) void actions.loadDesktops();
  }, [isOffered]);
  if (!isOffered) return null;
  const tooOld = desktops.items.filter((each) => each.runsBrowser === false && each.agents.some(({ id, status }) => id === agent && status === "ready"));
  const maySwitchOn = me.role !== "member" || bot.createdBy === me.id;

  return (
    <Field orientation="horizontal">
      <FieldContent>
        <FieldLabel htmlFor="edit-bot-browser">Use websites in a browser on this computer</FieldLabel>
        <FieldDescription id="edit-bot-browser-about">
          It opens and uses websites in a browser of its own, signed in only where you sign in there yourself, and asks first whenever its security level says so.
          {!maySwitchOn && !bot.browserOnComputer && " Only owners, admins and whoever made this bot can switch it on."}
        </FieldDescription>
        {tooOld.length > 0 && (
          <FieldDescription id="edit-bot-browser-too-old" className="text-foreground">
            BotDesk on {new Intl.ListFormat("en").format(tooOld.map(({ name }) => name))} is too old for this. <Link href="/downloads">Update it</Link> there first.
          </FieldDescription>
        )}
      </FieldContent>
      <Switch id="edit-bot-browser" aria-describedby={tooOld.length > 0 ? "edit-bot-browser-about edit-bot-browser-too-old" : "edit-bot-browser-about"} checked={value ?? false} onCheckedChange={onChange}
        disabled={!maySwitchOn && !bot.browserOnComputer} />
    </Field>
  );
}
