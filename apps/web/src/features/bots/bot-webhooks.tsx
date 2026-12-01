import { useEffect, useState } from "react";
import { Plus, Webhook as WebhookIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { actions, useBotWebhooks, useCurrentUser, useIsDemo } from "@/data/store";
import type { Bot } from "@/data/types";
import { AddWebhookDialog } from "./add-webhook-dialog";
import { WebhookRow } from "./webhook-row";
import { WebhookUrlDialog } from "./webhook-url-dialog";

/**
 * A bot's webhooks (ADR 0027): secret URLs any app (Stripe, a form, Zapier, a deploy) can post events to.
 * Each event starts a task for the bot in its chat with whoever added the webhook. Everyone sees them;
 * owners and admins add, switch off, renew and remove them. A URL is shown once, when it's made.
 */
export function BotWebhooks({ bot }: { bot: Bot }) {
  const list = useBotWebhooks(bot.id);
  const isAdmin = useCurrentUser().role !== "member";
  const isDemo = useIsDemo();
  const [adding, setAdding] = useState(false);
  const [shown, setShown] = useState<{ name: string; url: string } | null>(null);

  useEffect(() => {
    void actions.loadWebhooks(bot.id);
  }, [bot.id]);

  return (
    <section aria-labelledby={`webhooks-${bot.id}`} className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <h3 id={`webhooks-${bot.id}`} className="flex items-center gap-1.5 text-sm font-semibold">
          <WebhookIcon className="size-4 text-muted-foreground" aria-hidden /> Webhooks
        </h3>
        {isAdmin && !isDemo && (
          <Button variant="outline" size="sm" onClick={() => setAdding(true)}>
            <Plus /> Add webhook
          </Button>
        )}
      </div>
      <p className="text-xs text-pretty text-muted-foreground">
        Let another app start a task for {bot.name}: it posts to a secret URL when something happens (a payment, a form, a failed
        deploy). What it sends is treated as outside content, so {bot.name} still asks before sending anything.
      </p>
      {isDemo ? (
        <p className="rounded-xl border border-dashed p-3 text-xs text-muted-foreground">Webhooks work when BotDesk is connected to its API, not in the demo.</p>
      ) : !list || (list.status === "loading" && list.items.length === 0) ? null : list.items.length === 0 ? (
        <p className="rounded-xl border border-dashed p-3 text-xs text-muted-foreground">
          {isAdmin ? "No webhooks yet." : "No webhooks yet. Owners and admins can add one."}
        </p>
      ) : (
        <ul className="divide-y rounded-xl border">
          {list.items.map((webhook) => (
            <WebhookRow key={webhook.id} bot={bot} webhook={webhook} canChange={isAdmin} onNewUrl={setShown} />
          ))}
        </ul>
      )}
      <AddWebhookDialog
        bot={bot}
        open={adding}
        onClose={() => setAdding(false)}
        onAdded={(name, url) => {
          setAdding(false);
          setShown({ name, url });
        }}
      />
      <WebhookUrlDialog shown={shown} onClose={() => setShown(null)} />
    </section>
  );
}
