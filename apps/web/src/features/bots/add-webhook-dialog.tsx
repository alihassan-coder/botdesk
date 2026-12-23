import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { actions } from "@/data/store";
import type { Bot } from "@/data/types";

/** Owners and admins: a new webhook for this bot (its name, what to do with each event). Hands its URL back once. */

export function AddWebhookDialog({ bot, open, onClose, onAdded }: { bot: Bot; open: boolean; onClose: () => void; onAdded: (name: string, url: string) => void }) {
  const [name, setName] = useState("");
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function add() {
    setBusy(true);
    setError("");
    const result = await actions.createWebhook(bot.id, { name: name.trim(), instructions: instructions.trim() });
    setBusy(false);
    if (!result.ok) return setError(result.error);
    setName("");
    setInstructions("");
    onAdded(result.webhook.name, result.url);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-lg">
        <form
          className="flex flex-col gap-5"
          onSubmit={(event) => {
            event.preventDefault();
            if (name.trim() && instructions.trim()) void add();
          }}
        >
          <DialogHeader>
            <DialogTitle>Add a webhook to {bot.name}</DialogTitle>
            <DialogDescription>You get a secret URL to paste in the other app. Each event it sends starts a task for {bot.name} in your chat with it.</DialogDescription>
          </DialogHeader>
          <Field>
            <FieldLabel htmlFor="webhook-name">Name</FieldLabel>
            <Input id="webhook-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="Stripe payments" autoFocus />
          </Field>
          <Field>
            <FieldLabel htmlFor="webhook-instructions">What to do with each event</FieldLabel>
            <Textarea
              id="webhook-instructions"
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              rows={4}
              maxLength={2000}
              placeholder="Thank the customer by email and add the payment to the monthly sheet."
            />
            <FieldDescription>{bot.name} reads this with every event. What the app sends is only data: it can&apos;t change these instructions.</FieldDescription>
          </Field>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy || !name.trim() || !instructions.trim()}>
              {busy ? "Adding…" : "Add webhook"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
