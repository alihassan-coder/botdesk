import { useState } from "react";
import { TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { TimeAgo } from "@/components/time-ago";
import { Button } from "@/components/ui/button";
import { Field, FieldContent, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Switch } from "@/components/ui/switch";
import { actions } from "@/data/store";
import type { SlackApp } from "@/data/types";
import { pluralize } from "@/lib/format";
import { RemoveSlack } from "./remove-slack";

/** The organization's Slack app once it's there: whether it works, who uses it, and the owner's switch. */
export function SlackAppCard({ app, canManage, onChangeKeys }: { app: SlackApp; canManage: boolean; onChangeKeys: () => void }) {
  const [saving, setSaving] = useState(false);

  async function setApprovals(allowed: boolean) {
    setSaving(true);
    const result = await actions.setSlackApprovals(allowed);
    setSaving(false);
    if (!result.ok) toast.error(result.error);
  }

  return (
    <div className="flex max-w-xl flex-col gap-6">
      <div className="flex flex-wrap items-start gap-3 rounded-2xl border p-4">
        <div className="min-w-0 flex-1 basis-48">
          <p className="font-medium">{app.state === "on" ? "Connected to" : "Not working in"} {app.workspace}</p>
          <p className="text-sm text-muted-foreground">
            {pluralize(app.people, "person", "people")} connected.
            {app.lastHeardAt && <> Last heard <TimeAgo iso={app.lastHeardAt} />.</>}
          </p>
        </div>
        {canManage && (
          <div className="flex gap-2">
            <Button size="sm" variant={app.state === "on" ? "outline" : "default"} className="max-sm:h-11" onClick={onChangeKeys}>Change keys</Button>
            <RemoveSlack workspace={app.workspace} />
          </div>
        )}
        {app.problem && <Trouble>{app.problem}</Trouble>}
        {app.shared && <Trouble>Another server is using the same keys, so some messages go missing here. Give each server a Slack app of its own.</Trouble>}
      </div>
      <Field orientation="horizontal">
        <FieldContent>
          <FieldLabel htmlFor="slack-approvals">Members may approve small things from Slack</FieldLabel>
          <FieldDescription>Only what a card there shows completely. Spending, deleting and anything about access is always decided in BotDesk.</FieldDescription>
        </FieldContent>
        <Switch id="slack-approvals" checked={app.approvals} disabled={!canManage || saving} onCheckedChange={(allowed) => void setApprovals(allowed)} />
      </Field>
    </div>
  );
}

function Trouble({ children }: { children: React.ReactNode }) {
  return (
    <p role="alert" className="flex basis-full items-start gap-2 text-sm text-destructive">
      <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden /> <span className="text-pretty">{children}</span>
    </p>
  );
}
