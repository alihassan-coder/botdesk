import { useId, useState } from "react";
import { ExternalLink } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Field, FieldContent, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { actions, useBots, type ActionResult } from "@/data/store";
import type { MySlack } from "@/data/types";

/** Radix Select can't hold an empty value (bot ids never look like it). */
const BOTDESK_PICKS = "botdesk-picks";

/** Your Slack account is connected: who answers a message that names nobody, and what you may approve from there. */
export function SlackConnected({ mine, account }: { mine: MySlack; account: NonNullable<MySlack["account"]> }) {
  const bots = useBots();
  const firstId = useId();
  const [saving, setSaving] = useState(false);
  const picked = bots.find((bot) => bot.id === account.answersFirst)?.name;

  async function save(action: Promise<ActionResult>, said?: string) {
    setSaving(true);
    const result = await action;
    setSaving(false);
    if (!result.ok) toast.error(result.error);
    else if (said) toast.success(said);
  }

  return (
    <>
      <div className="flex flex-wrap items-center gap-3 rounded-2xl border p-4">
        <div className="min-w-0 flex-1 basis-48">
          <p className="font-medium break-words">Connected as {account.name || "you"} in {mine.workspace}</p>
          <p className="text-sm text-muted-foreground">Not you? Disconnect it.</p>
        </div>
        <div className="flex gap-2">
          {mine.openUrl && (
            <Button asChild size="sm" variant="outline" className="max-sm:h-11">
              <a href={mine.openUrl} target="_blank" rel="noreferrer">Open Slack <ExternalLink aria-hidden /></a>
            </Button>
          )}
          <Button size="sm" variant="ghost" className="max-sm:h-11" disabled={saving} onClick={() => void save(actions.disconnectSlack(), "Slack disconnected. Your chats stay here.")}>
            Disconnect
          </Button>
        </div>
      </div>
      <Field>
        <FieldLabel htmlFor={firstId}>Who answers first?</FieldLabel>
        <Select
          value={account.firstBotId ?? BOTDESK_PICKS}
          disabled={saving}
          onValueChange={(botId) => void save(actions.changeMySlack({ firstBotId: botId === BOTDESK_PICKS ? null : botId }))}
        >
          <SelectTrigger id={firstId} className="w-full @md:w-72"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value={BOTDESK_PICKS}>{picked && !account.firstBotId ? `BotDesk picks (${picked})` : "BotDesk picks"}</SelectItem>
            {bots.map((bot) => <SelectItem key={bot.id} value={bot.id}>{bot.name}</SelectItem>)}
          </SelectContent>
        </Select>
        <FieldDescription>Gets a new message that names nobody. Start one with a bot&apos;s name to reach someone else.</FieldDescription>
      </Field>
      <Field orientation="horizontal">
        <FieldContent>
          <FieldLabel htmlFor="slack-approve">Let me approve small things from Slack</FieldLabel>
          <FieldDescription>{mine.approvals ? "Big ones still open BotDesk." : "Switched off for your organization. An owner or admin can change that."}</FieldDescription>
        </FieldContent>
        <Switch id="slack-approve" checked={mine.approvals && account.mayApprove} disabled={!mine.approvals || saving}
          onCheckedChange={(mayApprove) => void save(actions.changeMySlack({ mayApprove }))} />
      </Field>
    </>
  );
}
