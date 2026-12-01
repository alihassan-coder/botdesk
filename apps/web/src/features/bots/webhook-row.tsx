import { toast } from "sonner";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { TimeAgo } from "@/components/time-ago";
import { actions } from "@/data/store";
import type { Bot, Webhook } from "@/data/types";
import { pluralize } from "@/lib/format";

/** One webhook: its name, what it does, when it last got an event; for owners and admins, its switch, New URL and Remove. */

export function WebhookRow({ bot, webhook, canChange, onNewUrl }: { bot: Bot; webhook: Webhook; canChange: boolean; onNewUrl: (shown: { name: string; url: string }) => void }) {
  return (
    <li className="flex flex-col gap-1.5 px-3 py-2.5">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium">{webhook.name}</p>
          <p className="line-clamp-2 text-xs text-muted-foreground">{webhook.instructions}</p>
        </div>
        <Switch
          checked={webhook.enabled}
          disabled={!canChange}
          aria-label={`Use ${webhook.name}`}
          onCheckedChange={async (enabled) => {
            const result = await actions.updateWebhook(bot.id, webhook.id, { enabled });
            if (!result.ok) toast.error(result.error);
          }}
        />
      </div>
      <p className="text-xs text-muted-foreground">
        URL ending …{webhook.secretHint} · {pluralize(webhook.received, "event")}
        {webhook.lastReceivedAt && (
          <>
            {" "}
            · last <TimeAgo iso={webhook.lastReceivedAt} />
          </>
        )}
      </p>
      {canChange && (
        <div className="flex gap-1">
          <Button
            variant="ghost"
            size="sm"
            onClick={async () => {
              const result = await actions.newWebhookUrl(bot.id, webhook.id);
              if (result.ok) onNewUrl({ name: webhook.name, url: result.url });
              else toast.error(result.error);
            }}
          >
            New URL
          </Button>
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="ghost" size="sm" className="text-destructive hover:text-destructive">
                Remove
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Remove {webhook.name}?</AlertDialogTitle>
                <AlertDialogDescription>Its URL stops working at once. Apps still posting to it get an error.</AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Keep it</AlertDialogCancel>
                <AlertDialogAction
                  variant="destructive"
                  onClick={async () => {
                    const result = await actions.removeWebhook(bot.id, webhook.id);
                    if (!result.ok) toast.error(result.error);
                  }}
                >
                  Remove
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      )}
    </li>
  );
}
